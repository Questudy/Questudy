"""탐험 지도 생성 (QS-12 분기 지도·노드별 문제, 웹형 지도 알고리즘).

구조
- 중앙 출발점 → 자료마다 한 방향으로 펼쳐지는 영역. 영역끼리는 출발점으로만 이어진다.
- 영역의 첫 전투 노드(입구)는 하나이고, 그 뒤로 전투 노드가 층(깊이)별로 1~3개씩 놓인다.
- 이웃한 두 층 사이 간선은 서로 엇갈리지 않는 단조 경로로 만든다. 그래서 모든 노드는 앞층에
  부모가 하나 이상, 뒤층에 자식이 하나 이상 있고(고립 노드 없음), 분기와 합류가 생긴다.
- 난이도는 지도를 만들 때 사용자가 1~10 중에서 고른다(팀 결정 2026-11-29). 지도 안에는
  난이도 선택 노드가 없다. AI가 그 난이도로 만든 문제를 받아 그대로 배치한다.

문제 배정
- 노드당 몬스터 2~3마리, 몬스터 한 마리가 문제 하나를 낸다. 같은 문제를 두 번 쓰지 않는다.
- 전투 노드 수는 문제 수에 맞춘다 (약 문제 수 ÷ 2.5, 최대 12). 최소 구성(문제 2개)도 못 만들면
  MapGenerationError를 낸다. 지도에 다 못 넣은 문제는 버리지 않고 area.spare_question_ids로 보관한다.
- 문제를 쪽번호 순으로 정렬해 중앙에 가까운 노드부터 나눠 준다. 중앙에서 멀어질수록 자료의 뒷부분을 다룬다.
"""

from __future__ import annotations

import math
import random
import secrets
from dataclasses import dataclass, field
from itertools import pairwise

from ..questions import Question, QuestionSet
from .config import GameConfig
from .content import AREA_PALETTE, ENEMY_KINDS
from .models import (
    MAX_DIFFICULTY,
    MIN_DIFFICULTY,
    GameMap,
    MapArea,
    MapEdge,
    MapNode,
    NodeKind,
)


class MapGenerationError(Exception):
    def __init__(self, code: str, message: str, **detail: object) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail

    def to_dict(self) -> dict[str, object]:
        return {"code": self.code, "message": self.message, **self.detail}


@dataclass
class _AreaPlan:
    source: QuestionSet
    pool: list[Question]
    battle_nodes: int = 0
    layers: list[list[str]] = field(default_factory=list)


START_TITLE = "출발의 광장"


def generate_map(
    sources: list[QuestionSet],
    *,
    difficulty: int | None = None,
    config: GameConfig | None = None,
    seed: int | None = None,
    map_id: str | None = None,
    title: str | None = None,
) -> GameMap:
    """문제 묶음으로 지도를 만든다.

    difficulty: 사용자가 지도 생성 때 고른 난이도(1~10). 생략하면 입력 JSON의 difficulty_level을 쓴다.
    """
    config = config or GameConfig()
    seed = seed if seed is not None else secrets.randbelow(2**31)
    rng = random.Random(seed)
    if not sources:
        raise MapGenerationError("no_sources", "지도를 만들 자료가 없습니다.")
    ids = [s.document_id for s in sources]
    if len(set(ids)) != len(ids):
        raise MapGenerationError("duplicate_document", "같은 자료가 두 번 들어 있습니다.")
    difficulty = _resolve_difficulty(difficulty, sources)

    plans = [_plan_area(s, config) for s in sources]
    _assign_node_budget(plans, config)

    nodes: list[MapNode] = [MapNode(id="start", kind=NodeKind.START, title=START_TITLE)]
    edges: list[MapEdge] = []
    areas: list[MapArea] = []
    questions: dict[str, Question] = {}
    angles = _area_angles(len(plans))

    for index, plan in enumerate(plans):
        area_id = f"a{index + 1}"
        area_nodes, area_edges, used = _build_area(area_id, plan, config, rng)
        edges.append(MapEdge(source="start", target=area_nodes[0].id))
        nodes.extend(area_nodes)
        edges.extend(area_edges)
        spare = [q for q in plan.pool if q.id not in used]
        questions.update({q.id: q for q in plan.pool})
        palette = AREA_PALETTE[index % len(AREA_PALETTE)]
        areas.append(
            MapArea(
                id=area_id,
                document_id=plan.source.document_id,
                file_name=plan.source.file_name,
                document_title=plan.source.title,
                page_count=plan.source.page_count,
                name=plan.source.title,
                angle=angles[index],
                node_ids=[n.id for n in area_nodes],
                spare_question_ids=[q.id for q in spare],
                **palette,
            )
        )

    game_map = GameMap(
        id=map_id or f"map-{seed:08x}",
        title=title or (sources[0].title if len(sources) == 1 else f"{sources[0].title} 외 {len(sources) - 1}개"),
        seed=seed,
        difficulty=difficulty,
        config=config,
        areas=areas,
        nodes=nodes,
        edges=edges,
        questions=questions,
    )
    _layout(game_map, plans, config)
    problems = validate_map(game_map)
    if problems:  # 생성 규칙 위반은 버그이므로 지도 대신 오류를 돌려준다.
        raise MapGenerationError("invalid_map", "지도 검증에 실패했습니다.", problems=problems)
    return game_map


def _resolve_difficulty(difficulty: int | None, sources: list[QuestionSet]) -> int:
    if difficulty is None:
        levels = {s.difficulty_level for s in sources if s.difficulty_level is not None}
        if len(levels) > 1:
            raise MapGenerationError("difficulty_mismatch", "자료마다 난이도가 다릅니다. 지도 하나는 난이도 하나로 만듭니다.")
        difficulty = levels.pop() if levels else None
    if difficulty is None:
        raise MapGenerationError("difficulty_required", f"지도 난이도({MIN_DIFFICULTY}~{MAX_DIFFICULTY})를 골라 주세요.")
    if type(difficulty) is not int or not MIN_DIFFICULTY <= difficulty <= MAX_DIFFICULTY:
        raise MapGenerationError("invalid_difficulty", f"난이도는 {MIN_DIFFICULTY}~{MAX_DIFFICULTY} 사이의 정수여야 합니다.")
    return difficulty


# --------------------------------------------------------------------- 계획
def _plan_area(source: QuestionSet, config: GameConfig) -> _AreaPlan:
    seen: set[str] = set()
    for q in source.questions:
        if q.id in seen:
            raise MapGenerationError("duplicate_question_id", f"문제 ID가 중복됩니다: {q.id}")
        seen.add(q.id)
    pool = sorted(source.questions, key=lambda q: q.source_page)  # 같은 쪽 안에서는 입력 순서 유지
    needed = config.min_battle_nodes_per_area * config.min_enemies_per_node
    if len(pool) < needed:
        raise MapGenerationError(
            "insufficient_questions",
            f"'{source.title}'의 문제가 {len(pool)}개라 지도를 만들 수 없습니다 (최소 {needed}개).",
            document_id=source.document_id,
            count=len(pool),
            needed=needed,
        )
    return _AreaPlan(source=source, pool=pool)


def _assign_node_budget(plans: list[_AreaPlan], config: GameConfig) -> None:
    for plan in plans:
        usable = len(plan.pool)
        wanted = round(usable / config.target_enemies_per_node)
        cap = min(config.max_battle_nodes_per_area, usable // config.min_enemies_per_node)
        plan.battle_nodes = max(config.min_battle_nodes_per_area, min(cap, wanted))
    total = sum(p.battle_nodes for p in plans)
    if total > config.max_battle_nodes_total:
        floor = config.min_battle_nodes_per_area
        if floor * len(plans) > config.max_battle_nodes_total:
            raise MapGenerationError("too_many_areas", "자료가 너무 많아 지도 최대 크기 안에 영역을 배치할 수 없습니다.")
        scale = config.max_battle_nodes_total / total
        for plan in plans:
            plan.battle_nodes = max(floor, math.floor(plan.battle_nodes * scale))
        spare = config.max_battle_nodes_total - sum(p.battle_nodes for p in plans)
        for plan in sorted(plans, key=lambda p: len(p.pool), reverse=True):
            if spare <= 0:
                break
            if plan.battle_nodes < min(config.max_battle_nodes_per_area, len(plan.pool) // config.min_enemies_per_node):
                plan.battle_nodes += 1
                spare -= 1


def _enemy_counts(battle_nodes: int, usable: int, config: GameConfig, rng: random.Random) -> list[int]:
    """노드별 몬스터 수 (2~3마리).

    노드 수가 상한에 걸리지 않았으면 문제를 모두 쓴다 (노드 수를 문제 수 / 2.5로 정했으므로 항상 2~3마리 안에 든다).
    상한에 걸렸으면 평균 target_enemies_per_node마리로 맞추고 남는 문제는 여분으로 둔다.
    """
    lo, hi = config.min_enemies_per_node, config.max_enemies_per_node
    if battle_nodes >= round(usable / config.target_enemies_per_node):
        total = usable
    else:
        total = round(battle_nodes * config.target_enemies_per_node)
    total = max(battle_nodes * lo, min(total, usable, battle_nodes * hi))
    counts = [lo] * battle_nodes
    remaining = total - battle_nodes * lo
    while remaining > 0:
        open_slots = [i for i, c in enumerate(counts) if c < hi]
        counts[rng.choice(open_slots)] += 1
        remaining -= 1
    return counts


def _layer_widths(total: int, max_width: int, rng: random.Random) -> list[int]:
    widths: list[int] = []
    previous = 1
    remaining = total
    while remaining > 0:
        options = list(range(1, min(max_width, remaining) + 1))
        weights = [(3.0 if w == 2 else 2.0 if w == 3 else 1.5) * (1.0 if abs(w - previous) <= 1 else 0.3) for w in options]
        width = rng.choices(options, weights)[0]
        widths.append(width)
        remaining -= width
        previous = width
    return widths


def _link_layers(upper: list[str], lower: list[str], rng: random.Random) -> list[MapEdge]:
    """두 층을 엇갈리지 않게 잇는다. 모든 노드가 한 개 이상의 간선을 가진다."""
    i = j = 0
    pairs = {(0, 0)}
    while (i, j) != (len(upper) - 1, len(lower) - 1):
        if i == len(upper) - 1:
            j += 1
        elif j == len(lower) - 1:
            i += 1
        else:
            move = rng.choices([(1, 0), (0, 1), (1, 1)], [1.0, 1.0, 1.4])[0]
            i, j = i + move[0], j + move[1]
        pairs.add((i, j))
    return [MapEdge(source=upper[a], target=lower[b]) for a, b in sorted(pairs)]


# --------------------------------------------------------------------- 구성
def _build_area(area_id: str, plan: _AreaPlan, config: GameConfig, rng: random.Random):
    source = plan.source
    counts = _enemy_counts(plan.battle_nodes, len(plan.pool), config, rng)
    # 영역 입구는 노드 하나로 두어, 영역끼리는 출발점으로만 이어지게 한다.
    widths = [1] + (_layer_widths(plan.battle_nodes - 1, config.max_layer_width, rng) if plan.battle_nodes > 1 else [])

    nodes: list[MapNode] = []
    layers: list[list[str]] = []
    battle_index = 0
    for width in widths:
        layer: list[str] = []
        for _ in range(width):
            count = counts[battle_index]
            battle_index += 1
            node = MapNode(
                id=f"{area_id}-{battle_index}",
                kind=NodeKind.BATTLE,
                area_id=area_id,
                sequence=battle_index,
                depth=len(layers) + 1,
                monster_count=count,
                enemy_kinds=[rng.choice(ENEMY_KINDS)[0] for _ in range(count)],
            )
            nodes.append(node)
            layer.append(node.id)
        layers.append(layer)
    plan.layers = layers

    edges: list[MapEdge] = []
    for upper, lower in pairwise(layers):
        edges.extend(_link_layers(upper, lower, rng))

    # 문제 배정: 안쪽 노드부터 쪽번호 순으로
    used: set[str] = set()
    cursor = 0
    questions = {q.id: q for q in plan.pool}
    for node in nodes:
        picked = plan.pool[cursor : cursor + node.monster_count]
        cursor += node.monster_count
        node.question_ids = [q.id for q in picked]
        used.update(node.question_ids)
        pages = [q.source_page for q in picked]
        node.pages = (min(pages), max(pages))
        concepts: list[str] = []
        for qid in node.question_ids:
            concept = questions[qid].concept
            if concept and concept not in concepts:
                concepts.append(concept)
        node.concepts = concepts[:3]
        page_label = f"{node.pages[0]}쪽" if node.pages[0] == node.pages[1] else f"{node.pages[0]}–{node.pages[1]}쪽"
        node.title = concepts[0] if concepts else f"{page_label} 도전"
        node.description = f"{source.title} {page_label} 내용을 확인하는 전투예요."
    return nodes, edges, used


# --------------------------------------------------------------------- 배치
def _area_angles(count: int) -> list[float]:
    """화면 좌표(오른쪽 x+, 아래쪽 y+) 기준 각 영역의 방향(라디안)."""
    if count == 1:
        base = 0.0
    elif count == 2:
        base = math.pi
    else:
        base = math.radians(270 - 180 / count)
    return [(base + 2 * math.pi * i / count) % (2 * math.pi) for i in range(count)]


def _layout(game_map: GameMap, plans: list[_AreaPlan], config: GameConfig) -> None:
    step, gap, first = 125.0, 150.0, 160.0
    sector = 2 * math.pi / len(plans)
    half = min(sector / 2, 1.2) * 0.8
    relative: dict[str, tuple[float, float]] = {"start": (0.0, 0.0)}
    lateral_extent: dict[str, float] = {}
    for area, plan in zip(game_map.areas, plans, strict=True):
        ux, uy = math.cos(area.angle), math.sin(area.angle)
        vx, vy = -uy, ux
        widest = 0.0
        for depth, layer in enumerate(plan.layers):
            along = first + depth * step
            limit = along * math.tan(half) if len(plans) > 1 else float("inf")
            for j, node_id in enumerate(layer):
                lateral = (j - (len(layer) - 1) / 2) * gap
                lateral = max(-limit, min(limit, lateral))
                widest = max(widest, abs(lateral))
                relative[node_id] = (along * ux + lateral * vx, along * uy + lateral * vy)
        lateral_extent[area.id] = widest

    margin = 110.0
    max_x = max(abs(x) for x, _ in relative.values()) or 1.0
    max_y = max(abs(y) for _, y in relative.values()) or 1.0
    scale = min(1.0, (config.world_width / 2 - margin) / max_x, (config.world_height / 2 - margin) / max_y)
    cx, cy = config.world_width / 2, config.world_height / 2
    for node in game_map.nodes:
        rx, ry = relative[node.id]
        node.x = round(cx + rx * scale, 1)
        node.y = round(cy + ry * scale, 1)

    for area in game_map.areas:
        members = [game_map.node(i) for i in area.node_ids]
        xs, ys = [n.x for n in members], [n.y for n in members]
        pad = 80.0
        area.bounds = (min(xs) - pad, min(ys) - pad, max(xs) - min(xs) + 2 * pad, max(ys) - min(ys) + 2 * pad)
        ux, uy = math.cos(area.angle), math.sin(area.angle)
        offset = (lateral_extent[area.id] + 110) * scale
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        area.label = (round(mx - uy * offset, 1), round(my + ux * offset, 1))
        area.dx = round(ux)
        area.dy = round(uy)


# --------------------------------------------------------------------- 검증
def validate_map(game_map: GameMap) -> list[str]:
    """지도 구조 규칙을 확인하고 위반 목록을 돌려준다 (빈 목록이면 정상)."""
    problems: list[str] = []
    starts = [n for n in game_map.nodes if n.kind == NodeKind.START]
    if len(starts) != 1:
        return ["출발점이 정확히 하나여야 합니다."]
    start = starts[0].id
    ids = {n.id for n in game_map.nodes}
    if len(ids) != len(game_map.nodes):
        problems.append("노드 ID가 중복됩니다.")
    for e in game_map.edges:
        if e.source not in ids or e.target not in ids:
            problems.append(f"없는 노드를 잇는 간선: {e.source}→{e.target}")
        elif e.source == e.target:
            problems.append(f"자기 자신으로 가는 간선: {e.source}")
    if problems:
        return problems

    # 도달 가능성 (고립 노드 없음)
    seen = {start}
    frontier = [start]
    while frontier:
        nxt = []
        for node_id in frontier:
            for child in game_map.children(node_id):
                if child not in seen:
                    seen.add(child)
                    nxt.append(child)
        frontier = nxt
    unreachable = ids - seen
    if unreachable:
        problems.append(f"출발점에서 도달할 수 없는 노드: {sorted(unreachable)}")
    if game_map.parents(start):
        problems.append("출발점으로 들어오는 간선이 있습니다.")

    used_questions: set[str] = set()
    lo, hi = game_map.config.min_enemies_per_node, game_map.config.max_enemies_per_node
    for node in game_map.nodes:
        for child_id in game_map.children(node.id):
            child = game_map.node(child_id)
            if child.depth <= node.depth:
                problems.append(f"간선이 바깥쪽으로 향하지 않습니다: {node.id}→{child_id}")
            if node.kind != NodeKind.START and child.area_id != node.area_id:
                problems.append(f"서로 다른 자료 영역이 중앙 밖에서 이어졌습니다: {node.id}→{child_id}")
        if node.kind == NodeKind.BATTLE:
            if not lo <= node.monster_count <= hi:
                problems.append(f"{node.id}: 몬스터 수 {node.monster_count} (허용 {lo}~{hi})")
            if len(node.question_ids) != node.monster_count:
                problems.append(f"{node.id}: 문제 {len(node.question_ids)}개 (몬스터 {node.monster_count})")
            for qid in node.question_ids:
                if qid not in game_map.questions:
                    problems.append(f"{node.id}: 없는 문제 {qid}")
                if qid in used_questions:
                    problems.append(f"문제가 두 번 배치되었습니다: {qid}")
                used_questions.add(qid)
            if len(node.enemy_kinds) != node.monster_count:
                problems.append(f"{node.id}: 몬스터 종류 수 불일치")
    for area in game_map.areas:
        entrances = [c for c in game_map.children(start) if game_map.node(c).area_id == area.id]
        if len(entrances) != 1:
            problems.append(f"{area.id}: 입구가 {len(entrances)}개입니다.")
        overlap = set(area.spare_question_ids) & used_questions
        if overlap:
            problems.append(f"{area.id}: 배치된 문제가 여분 목록에도 있습니다: {sorted(overlap)[:3]}")
    if not game_map.battle_ids:
        problems.append("전투 노드가 없습니다.")
    return problems
