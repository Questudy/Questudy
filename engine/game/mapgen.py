"""탐험 지도 생성 (QS-12 분기 지도·노드별 문제, 타원형 평면 연결망 통합).

구조
- 그래프 토폴로지와 2D 좌표는 `backend.map_generator.generate_web_map()`의
  전방위 360° 타원형 평면 연결망(Elliptical Web) 알고리즘을 단일 진실 원천으로 사용한다.
- 초기 버전에서는 단일·복수 자료 모두 별도 자료 영역을 격리하지 않고 중앙 출발점(`start`)
  주변 타원 영역에 고립 구역 없이 무작위 좌표로 통합 배치한다.
- 간선은 교차 0과 최소 이격을 유지하는 무향 평면 연결 그래프이며, 분기·합류와 인접 횡단 연결을 포함한다.
  표현상 `source → target`은 `(depth, order)` 오름차순으로 정렬해 최단 경로 선행 노드가 항상 앞에 오도록 한다.
- 난이도는 지도를 만들 때 사용자가 상·중·하(1~3) 중에서 고른다(팀 결정). 지도 안에는
  난이도 선택 노드가 없다. AI가 그 난이도로 만든 문제를 받아 그대로 배치한다.

문제 배정
- 노드당 몬스터 2~3마리, 몬스터 한 마리가 문제 하나를 낸다. 같은 문제를 두 번 쓰지 않는다.
- 전투 노드 수는 문제 수에 맞춘다 (약 문제 수 ÷ 2.5, 자료당 최대 12). 최소 구성(문제 2개)도 못 만들면
  MapGenerationError를 낸다. 지도에 다 못 넣은 문제는 버리지 않고 area.spare_question_ids로 보관한다.
- 문제를 쪽번호 순으로 정렬해 중앙에 가까운 노드(낮은 depth)부터 나눠 준다.
"""

from __future__ import annotations

from collections import deque
import math
import random
import secrets
from dataclasses import dataclass

from backend.map_generator import (
    MapGenerationInput,
    WebLayoutConfig,
    _segments_intersect,
    generate_web_map,
)

from ..questions import Question, QuestionSet
from .config import GameConfig
from .content import AREA_PALETTE, ENEMY_KINDS
from .models import (
    DIFFICULTY_BY_LABEL,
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


START_TITLE = "출발의 광장"


def generate_map(
    sources: list[QuestionSet],
    *,
    difficulty: int | str | None = None,
    config: GameConfig | None = None,
    seed: int | None = None,
    map_id: str | None = None,
    title: str | None = None,
) -> GameMap:
    """문제 묶음으로 타원형 평면 연결망 탐험 지도를 만든다.

    difficulty: 사용자가 지도 생성 때 고른 난이도. 1~3 또는 '하'·'중'·'상'. 생략하면 입력 JSON의 difficulty_level을 쓴다.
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
    total_battles = sum(plan.battle_nodes for plan in plans)

    # 1) backend.map_generator의 타원형 평면 연결망 생성 (그래프 + 2D 좌표 단일 소스)
    web_graph = generate_web_map(
        MapGenerationInput(
            battle_node_count=total_battles,
            seed=seed,
            config=WebLayoutConfig(),
        )
    )

    # 2) 엔진 월드 크기(config.world_width x world_height)에 균일 스케일로 정규화
    scaled_coords = _scale_to_engine_world(web_graph, config)
    start_x, start_y = scaled_coords[web_graph.start_node_id]

    # 3) 타원형 그래프의 전투 노드를 중앙 가까운 순(depth, 각도)으로 정렬해 자료별 배정
    web_battles = [n for n in web_graph.nodes if n.kind == "battle"]
    web_battles.sort(
        key=lambda n: (
            n.depth,
            math.atan2(scaled_coords[n.id][1] - start_y, scaled_coords[n.id][0] - start_x)
            % (2.0 * math.pi),
        )
    )

    area_web_nodes = _assign_nodes_to_plans(web_battles, plans)

    nodes: list[MapNode] = [
        MapNode(
            id="start",
            kind=NodeKind.START,
            title=START_TITLE,
            depth=0,
            x=start_x,
            y=start_y,
        )
    ]
    areas: list[MapArea] = []
    questions: dict[str, Question] = {}
    id_map: dict[str, str] = {web_graph.start_node_id: "start"}
    depth_by_id: dict[str, int] = {"start": 0}

    for index, (plan, assigned) in enumerate(zip(plans, area_web_nodes, strict=True)):
        area_id = f"a{index + 1}"
        # 자료 내에서도 중앙에 가까운(depth 낮은) 노드부터 순번과 쪽번호 순 문제를 배정한다.
        assigned_sorted = sorted(
            assigned,
            key=lambda n: (
                n.depth,
                math.atan2(scaled_coords[n.id][1] - start_y, scaled_coords[n.id][0] - start_x)
                % (2.0 * math.pi),
            ),
        )
        counts = _enemy_counts(plan.battle_nodes, len(plan.pool), config, rng)
        area_nodes: list[MapNode] = []
        used: set[str] = set()
        cursor = 0
        q_lookup = {q.id: q for q in plan.pool}

        for seq, (web_node, monster_count) in enumerate(zip(assigned_sorted, counts, strict=True), start=1):
            engine_id = f"{area_id}-{seq}"
            id_map[web_node.id] = engine_id
            depth_by_id[engine_id] = web_node.depth
            nx, ny = scaled_coords[web_node.id]

            picked = plan.pool[cursor : cursor + monster_count]
            cursor += monster_count
            qids = [q.id for q in picked]
            used.update(qids)
            pages = [q.source_page for q in picked]
            page_range = (min(pages), max(pages))
            concepts: list[str] = []
            for qid in qids:
                concept = q_lookup[qid].concept
                if concept and concept not in concepts:
                    concepts.append(concept)
            page_label = (
                f"{page_range[0]}쪽"
                if page_range[0] == page_range[1]
                else f"{page_range[0]}–{page_range[1]}쪽"
            )

            area_nodes.append(
                MapNode(
                    id=engine_id,
                    kind=NodeKind.BATTLE,
                    area_id=area_id,
                    sequence=seq,
                    depth=web_node.depth,
                    x=nx,
                    y=ny,
                    title=concepts[0] if concepts else f"{page_label} 도전",
                    description=f"{plan.source.title} {page_label} 내용을 확인하는 전투예요.",
                    concepts=concepts[:3],
                    monster_count=monster_count,
                    enemy_kinds=[rng.choice(ENEMY_KINDS)[0] for _ in range(monster_count)],
                    question_ids=qids,
                    pages=page_range,
                )
            )

        nodes.extend(area_nodes)
        spare = [q for q in plan.pool if q.id not in used]
        questions.update(q_lookup)
        palette = AREA_PALETTE[index % len(AREA_PALETTE)]

        xs = [n.x for n in area_nodes]
        ys = [n.y for n in area_nodes]
        pad = 80.0
        bounds = (
            round(min(xs) - pad, 1),
            round(min(ys) - pad, 1),
            round(max(xs) - min(xs) + 2 * pad, 1),
            round(max(ys) - min(ys) + 2 * pad, 1),
        )
        mx = sum(xs) / len(xs)
        my = sum(ys) / len(ys)
        angle = math.atan2(my - start_y, mx - start_x) % (2.0 * math.pi)
        label_y = round(max(45.0, min(ys) - 42.0), 1)
        label_x = round(mx, 1)

        areas.append(
            MapArea(
                id=area_id,
                document_id=plan.source.document_id,
                file_name=plan.source.file_name,
                document_title=plan.source.title,
                page_count=plan.source.page_count,
                name=plan.source.title,
                angle=angle,
                dx=round(math.cos(angle)),
                dy=round(math.sin(angle)),
                label=(label_x, label_y),
                bounds=bounds,
                node_ids=[n.id for n in area_nodes],
                spare_question_ids=[q.id for q in spare],
                **palette,
            )
        )

    # 4) 간선 매핑 및 정렬: source는 항상 depth가 작거나 같은 쪽, parents[0]이 최단 경로 부모가 되도록 정렬
    node_order = {n.id: idx for idx, n in enumerate(nodes)}
    edge_tuples: list[tuple[tuple[int, int, int, int], str, str]] = []
    for web_edge in web_graph.edges:
        u = id_map[web_edge.from_id]
        v = id_map[web_edge.to_id]
        if (depth_by_id[u], node_order[u]) > (depth_by_id[v], node_order[v]):
            u, v = v, u
        sort_key = (depth_by_id[u], node_order[u], depth_by_id[v], node_order[v])
        edge_tuples.append((sort_key, u, v))
    edge_tuples.sort(key=lambda item: item[0])
    edges = [MapEdge(source=u, target=v) for _, u, v in edge_tuples]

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
    problems = validate_map(game_map)
    if problems:  # 생성 규칙 위반은 버그이므로 지도 대신 오류를 돌려준다.
        raise MapGenerationError("invalid_map", "지도 검증에 실패했습니다.", problems=problems)
    return game_map


def _scale_to_engine_world(web_graph, config: GameConfig) -> dict[str, tuple[float, float]]:
    """타원형 연결망의 좌표를 엔진 월드 크기(world_width x world_height) 안에 균일 스케일로 맞춘다."""
    src_cx = web_graph.world.width / 2.0
    src_cy = web_graph.world.height / 2.0
    relative = {n.id: (n.x - src_cx, n.y - src_cy) for n in web_graph.nodes}

    margin = 110.0
    max_x = max((abs(rx) for rx, _ in relative.values()), default=1.0) or 1.0
    max_y = max((abs(ry) for _, ry in relative.values()), default=1.0) or 1.0
    scale = min(
        1.0,
        (config.world_width / 2.0 - margin) / max_x,
        (config.world_height / 2.0 - margin) / max_y,
    )
    dst_cx = config.world_width / 2.0
    dst_cy = config.world_height / 2.0
    return {
        nid: (round(dst_cx + rx * scale, 1), round(dst_cy + ry * scale, 1))
        for nid, (rx, ry) in relative.items()
    }


def _assign_nodes_to_plans(web_battles: list, plans: list[_AreaPlan]) -> list[list]:
    """영역 격리 없이 전방위 타원형 노드들을 각 자료의 노드 예산만큼 고르게 배정한다."""
    if len(plans) == 1:
        return [list(web_battles)]

    assigned: list[list] = [[] for _ in plans]
    remaining = [plan.battle_nodes for plan in plans]
    cursor = 0
    for node in web_battles:
        # 아직 예산이 남은 자료에 라운드로빈으로 배정해 모든 자료가 중앙~외곽에 고르게 섞이도록 한다.
        while remaining[cursor] == 0:
            cursor = (cursor + 1) % len(plans)
        assigned[cursor].append(node)
        remaining[cursor] -= 1
        cursor = (cursor + 1) % len(plans)
    return assigned


def _resolve_difficulty(difficulty: int | str | None, sources: list[QuestionSet]) -> int:
    if difficulty is None:
        levels = {s.difficulty_level for s in sources if s.difficulty_level is not None}
        if len(levels) > 1:
            raise MapGenerationError("difficulty_mismatch", "자료마다 난이도가 다릅니다. 지도 하나는 난이도 하나로 만듭니다.")
        difficulty = levels.pop() if levels else None
    if difficulty is None:
        raise MapGenerationError("difficulty_required", "지도 난이도(하·중·상)를 골라 주세요.")
    if isinstance(difficulty, str) and difficulty in DIFFICULTY_BY_LABEL:
        difficulty = DIFFICULTY_BY_LABEL[difficulty]
    if type(difficulty) is not int or not MIN_DIFFICULTY <= difficulty <= MAX_DIFFICULTY:
        raise MapGenerationError("invalid_difficulty", f"난이도는 하·중·상({MIN_DIFFICULTY}~{MAX_DIFFICULTY}) 중 하나여야 합니다.")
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


# --------------------------------------------------------------------- 검증
def validate_map(game_map: GameMap) -> list[str]:
    """타원형 평면 연결망 지도 구조 규칙을 확인하고 위반 목록을 돌려준다 (빈 목록이면 정상)."""
    problems: list[str] = []
    starts = [n for n in game_map.nodes if n.kind == NodeKind.START]
    if len(starts) != 1:
        return ["출발점이 정확히 하나여야 합니다."]
    start = starts[0].id
    ids = {n.id for n in game_map.nodes}
    if len(ids) != len(game_map.nodes):
        problems.append("노드 ID가 중복됩니다.")

    seen_undirected: set[tuple[str, str]] = set()
    for e in game_map.edges:
        if e.source not in ids or e.target not in ids:
            problems.append(f"없는 노드를 잇는 간선: {e.source}→{e.target}")
        elif e.source == e.target:
            problems.append(f"자기 자신으로 가는 간선: {e.source}")
        else:
            pair = (min(e.source, e.target), max(e.source, e.target))
            if pair in seen_undirected:
                problems.append(f"중복된 간선: {e.source}↔{e.target}")
            seen_undirected.add(pair)
    if problems:
        return problems

    # 무향 도달 가능성 (고립 노드 없음)
    seen = {start}
    queue: deque[str] = deque([start])
    while queue:
        node_id = queue.popleft()
        for neighbor in game_map.neighbors(node_id):
            if neighbor not in seen:
                seen.add(neighbor)
                queue.append(neighbor)
    unreachable = ids - seen
    if unreachable:
        problems.append(f"출발점에서 도달할 수 없는 노드: {sorted(unreachable)}")
    if game_map.parents(start):
        problems.append("출발점으로 들어오는 간선이 있습니다.")

    # 평면성(간선 교차 0) 검사
    edge_list = game_map.edges
    for i in range(len(edge_list)):
        e1 = edge_list[i]
        n1a, n1b = game_map.node(e1.source), game_map.node(e1.target)
        for j in range(i + 1, len(edge_list)):
            e2 = edge_list[j]
            if len({e1.source, e1.target, e2.source, e2.target}) < 4:
                continue
            n2a, n2b = game_map.node(e2.source), game_map.node(e2.target)
            if _segments_intersect((n1a.x, n1a.y), (n1b.x, n1b.y), (n2a.x, n2a.y), (n2b.x, n2b.y)):
                problems.append(f"간선이 서로 교차합니다: {e1.source}-{e1.target} × {e2.source}-{e2.target}")
                break

    used_questions: set[str] = set()
    lo, hi = game_map.config.min_enemies_per_node, game_map.config.max_enemies_per_node
    for node in game_map.nodes:
        for child_id in game_map.children(node.id):
            child = game_map.node(child_id)
            if child.depth < node.depth:
                problems.append(f"간선 방향이 depth 역행입니다: {node.id}→{child_id}")
        if node.kind == NodeKind.BATTLE:
            if not any(game_map.node(p).depth == node.depth - 1 for p in game_map.parents(node.id)):
                problems.append(f"{node.id}: 출발점 방향 선행 노드가 없습니다.")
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
        overlap = set(area.spare_question_ids) & used_questions
        if overlap:
            problems.append(f"{area.id}: 배치된 문제가 여분 목록에도 있습니다: {sorted(overlap)[:3]}")
    if not game_map.battle_ids:
        problems.append("전투 노드가 없습니다.")
    return problems
