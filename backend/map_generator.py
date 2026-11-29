from __future__ import annotations

from collections import deque
import hashlib
import math
import random
from typing import Literal

from pydantic import BaseModel, Field, model_validator


MAX_BATTLE_NODES = 120
MIN_MONSTERS_PER_NODE = 1
MAX_MONSTERS_PER_NODE = 3


class WebLayoutConfig(BaseModel):
    """전방위 360° 타원형 연결망(Elliptical Web) 탐험 지도의 기하·연결 설정."""

    min_node_distance: float = Field(default=230.0, gt=0)
    min_edge_clearance: float = Field(default=85.0, ge=0)
    min_edge_angle_deg: float = Field(default=18.0, ge=0, lt=90)
    aspect_ratio_x: float = Field(default=1.20, ge=0.5, le=2.0)
    radial_scale_factor: float = Field(default=0.92, gt=0.4, le=2.0)
    gabriel_relax_factor: float = Field(default=0.88, ge=0.5, le=1.0)
    extra_link_probability: float = Field(default=0.50, ge=0.0, le=1.0)
    max_link_distance_ratio: float = Field(default=2.75, ge=1.2, le=5.0)
    max_node_degree: int = Field(default=6, ge=2, le=10)
    world_padding: float = Field(default=200.0, ge=0)
    min_world_width: int = Field(default=1600, ge=400)
    min_world_height: int = Field(default=1200, ge=400)


class MapGenerationInput(BaseModel):
    """순수 지도 그래프·좌표 생성 입력."""

    battle_node_count: int = Field(ge=1, le=MAX_BATTLE_NODES)
    total_question_count: int | None = Field(default=None, ge=1)
    seed: int | str | None = None
    config: WebLayoutConfig = Field(default_factory=WebLayoutConfig)

    @model_validator(mode="after")
    def validate_question_count_bounds(self) -> MapGenerationInput:
        if self.total_question_count is not None:
            min_q = self.battle_node_count * MIN_MONSTERS_PER_NODE
            max_q = self.battle_node_count * MAX_MONSTERS_PER_NODE
            if not (min_q <= self.total_question_count <= max_q):
                raise ValueError(
                    f"total_question_count는 전투 노드 수({self.battle_node_count}) 기준 "
                    f"{min_q}~{max_q} 사이여야 합니다."
                )
        return self


class WorldSize(BaseModel):
    width: int
    height: int


class MapNode(BaseModel):
    id: str
    kind: Literal["start", "battle"]
    depth: int
    ring: int
    x: float
    y: float
    monster_count: int


class MapEdge(BaseModel):
    from_id: str
    to_id: str
    edge_kind: Literal["radial", "branch", "ring"]


class GeneratedMapGraph(BaseModel):
    world: WorldSize
    start_node_id: str = "start"
    seed: int
    nodes: list[MapNode]
    edges: list[MapEdge]
    total_battle_nodes: int
    total_questions: int


class GeometryReport(BaseModel):
    """생성된 지도 그래프의 기하·연결성 검증 리포트."""

    is_connected: bool
    unreachable_node_ids: list[str]
    min_node_distance: float
    edge_crossings: int
    min_edge_clearance: float
    out_of_bounds_node_ids: list[str]
    has_branch: bool
    has_cycle: bool


Point = tuple[float, float]
RawEdge = tuple[str, str, Literal["radial", "branch", "ring"]]

_GOLDEN_ANGLE = math.pi * (3.0 - math.sqrt(5.0))


def _normalize_seed(seed: int | str | None) -> int:
    if seed is None:
        return random.SystemRandom().randrange(0, 2**31 - 1)
    if isinstance(seed, int):
        return seed
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") % (2**31 - 1)


def _dist(a: Point, b: Point) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _cross(o: Point, a: Point, b: Point) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _on_segment(a: Point, b: Point, p: Point, eps: float = 1e-9) -> bool:
    return (
        min(a[0], b[0]) - eps <= p[0] <= max(a[0], b[0]) + eps
        and min(a[1], b[1]) - eps <= p[1] <= max(a[1], b[1]) + eps
    )


def _segments_intersect(a: Point, b: Point, c: Point, d: Point, eps: float = 1e-9) -> bool:
    """끝점을 공유하지 않는 두 선분의 교차(접촉·공선 겹침 포함) 여부를 판정한다."""
    c1 = _cross(a, b, c)
    c2 = _cross(a, b, d)
    c3 = _cross(c, d, a)
    c4 = _cross(c, d, b)

    if ((c1 > eps and c2 < -eps) or (c1 < -eps and c2 > eps)) and (
        (c3 > eps and c4 < -eps) or (c3 < -eps and c4 > eps)
    ):
        return True

    if abs(c1) <= eps and _on_segment(a, b, c, eps):
        return True
    if abs(c2) <= eps and _on_segment(a, b, d, eps):
        return True
    if abs(c3) <= eps and _on_segment(c, d, a, eps):
        return True
    if abs(c4) <= eps and _on_segment(c, d, b, eps):
        return True
    return False


def _point_to_segment_distance(p: Point, a: Point, b: Point) -> float:
    vx = b[0] - a[0]
    vy = b[1] - a[1]
    seg_len_sq = vx * vx + vy * vy
    if seg_len_sq <= 1e-12:
        return _dist(p, a)
    t = ((p[0] - a[0]) * vx + (p[1] - a[1]) * vy) / seg_len_sq
    t = max(0.0, min(1.0, t))
    proj = (a[0] + t * vx, a[1] + t * vy)
    return _dist(p, proj)


def _angle_between_rays_deg(origin: Point, p1: Point, p2: Point) -> float:
    v1x, v1y = p1[0] - origin[0], p1[1] - origin[1]
    v2x, v2y = p2[0] - origin[0], p2[1] - origin[1]
    n1 = math.hypot(v1x, v1y)
    n2 = math.hypot(v2x, v2y)
    if n1 <= 1e-12 or n2 <= 1e-12:
        return 0.0
    cos_val = max(-1.0, min(1.0, (v1x * v2x + v1y * v2y) / (n1 * n2)))
    return math.degrees(math.acos(cos_val))


def _place_elliptical_nodes(
    battle_node_count: int,
    config: WebLayoutConfig,
    rng: random.Random,
) -> dict[str, Point]:
    """황금각(Fibonacci) 분포 + 유기적 지터로 중앙 start 주변 타원 영역에 노드를 고르게 배치한다."""
    positions: dict[str, Point] = {"start": (0.0, 0.0)}
    min_d = config.min_node_distance
    scale = min_d * config.radial_scale_factor
    rotation = rng.uniform(0.0, 2.0 * math.pi)

    for idx in range(1, battle_node_count + 1):
        r = scale * math.sqrt(idx + 0.6) + rng.uniform(-min_d * 0.25, min_d * 0.25)
        r = max(min_d * 1.08, r)
        theta = rotation + idx * _GOLDEN_ANGLE + rng.uniform(-0.28, 0.28)
        x = r * math.cos(theta) * config.aspect_ratio_x
        y = r * math.sin(theta)
        positions[f"node-{idx}"] = (x, y)

    return positions


def _relax_positions(
    positions: dict[str, Point],
    config: WebLayoutConfig,
    max_iterations: int = 80,
) -> None:
    """start를 원점에 고정한 채 모든 노드 쌍 간 최소 거리를 보장하도록 좌표를 완화한다."""
    node_ids = list(positions.keys())
    min_dist = config.min_node_distance
    min_start_dist = min_dist * 1.10

    for _ in range(max_iterations):
        max_shift = 0.0
        for i in range(len(node_ids)):
            u = node_ids[i]
            ux, uy = positions[u]
            for j in range(i + 1, len(node_ids)):
                v = node_ids[j]
                vx, vy = positions[v]
                dx = vx - ux
                dy = vy - uy
                target = min_start_dist if (u == "start" or v == "start") else min_dist
                if abs(dx) >= target or abs(dy) >= target:
                    continue
                d = math.hypot(dx, dy)
                if d >= target:
                    continue

                if d <= 1e-6:
                    dx, dy, d = 1.0, 0.0, 1.0
                overlap = (target - d) + 1.0
                nx, ny = dx / d, dy / d

                if u == "start":
                    positions[v] = (vx + nx * overlap, vy + ny * overlap)
                    max_shift = max(max_shift, overlap)
                elif v == "start":
                    positions[u] = (ux - nx * overlap, uy - ny * overlap)
                    ux, uy = positions[u]
                    max_shift = max(max_shift, overlap)
                else:
                    half = overlap * 0.5
                    positions[u] = (ux - nx * half, uy - ny * half)
                    positions[v] = (vx + nx * half, vy + ny * half)
                    ux, uy = positions[u]
                    max_shift = max(max_shift, half)

        if max_shift < 0.06:
            break


def _can_add_edge(
    u: str,
    v: str,
    positions: dict[str, Point],
    edges: list[RawEdge],
    adjacency: dict[str, set[str]],
    min_clearance: float,
    min_angle_deg: float,
    max_degree: int,
    *,
    enforce_degree: bool = True,
) -> bool:
    if u == v or v in adjacency[u]:
        return False

    if enforce_degree:
        if len(adjacency[u]) >= max_degree or len(adjacency[v]) >= max_degree:
            return False

    pu, pv = positions[u], positions[v]
    min_x, max_x = (pu[0], pv[0]) if pu[0] < pv[0] else (pv[0], pu[0])
    min_y, max_y = (pu[1], pv[1]) if pu[1] < pv[1] else (pv[1], pu[1])

    for a, b, _ in edges:
        if u in (a, b) or v in (a, b):
            if min_angle_deg > 0:
                shared = u if u in (a, b) else v
                other_new = v if shared == u else u
                other_old = b if a == shared else a
                if (
                    _angle_between_rays_deg(positions[shared], positions[other_new], positions[other_old])
                    < min_angle_deg
                ):
                    return False
            continue

        pa, pb = positions[a], positions[b]
        if (
            max(pa[0], pb[0]) < min_x
            or min(pa[0], pb[0]) > max_x
            or max(pa[1], pb[1]) < min_y
            or min(pa[1], pb[1]) > max_y
        ):
            continue
        if _segments_intersect(pu, pv, pa, pb):
            return False

    if min_clearance > 0:
        cmin_x, cmax_x = min_x - min_clearance, max_x + min_clearance
        cmin_y, cmax_y = min_y - min_clearance, max_y + min_clearance
        for w, pw in positions.items():
            if w == u or w == v:
                continue
            if not (cmin_x <= pw[0] <= cmax_x and cmin_y <= pw[1] <= cmax_y):
                continue
            if _point_to_segment_distance(pw, pu, pv) < min_clearance:
                return False

    return True


def _choose_start_links(battle_node_count: int) -> int:
    if battle_node_count <= 3:
        return battle_node_count
    if battle_node_count <= 7:
        return 3
    if battle_node_count <= 15:
        return 4
    return 5


def _build_elliptical_edges(
    positions: dict[str, Point],
    config: WebLayoutConfig,
    rng: random.Random,
) -> list[RawEdge]:
    """초기 방사 출발 + 평면 MST 골격 + Gabriel/근접 하이퍼레인 연결망을 구성한다."""
    edges: list[RawEdge] = []
    adjacency: dict[str, set[str]] = {nid: set() for nid in positions}
    battle_ids = [nid for nid in positions if nid != "start"]

    def add_edge(u: str, v: str, kind: Literal["radial", "branch", "ring"]) -> None:
        edges.append((u, v, kind))
        adjacency[u].add(v)
        adjacency[v].add(u)

    # 1단계: 중앙 start에서 사방으로 초기 출발 경로(규모별 1~5개) 연결
    target_start_links = _choose_start_links(len(battle_ids))
    near_start = sorted(battle_ids, key=lambda nid: _dist((0.0, 0.0), positions[nid]))
    for min_ang in (35.0, config.min_edge_angle_deg):
        for nid in near_start:
            if len(adjacency["start"]) >= target_start_links:
                break
            if _can_add_edge(
                "start",
                nid,
                positions,
                edges,
                adjacency,
                config.min_edge_clearance,
                min_ang,
                max(target_start_links, config.max_node_degree),
            ):
                add_edge("start", nid, "radial")
        if len(adjacency["start"]) >= target_start_links:
            break

    # 2단계: 평면 최소 신장 트리(MST)로 고립 섬 없이 모든 노드 100% 연결
    all_ids = set(positions.keys())

    def reachable_from_start() -> set[str]:
        visited = {"start"}
        queue: deque[str] = deque(["start"])
        while queue:
            cur = queue.popleft()
            for nxt in adjacency[cur]:
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)
        return visited

    while True:
        visited = reachable_from_start()
        unvisited = all_ids - visited
        if not unvisited:
            break

        # start에는 초기 출발 수 이상 과도하게 몰리지 않도록 전투 노드 간 연결을 우선한다.
        frontier_nodes = [nid for nid in visited if nid != "start"] or ["start"]
        pairs = [
            (_dist(positions[u], positions[v]), u, v)
            for u in frontier_nodes
            for v in unvisited
        ]
        pairs.sort(key=lambda item: item[0])

        linked = False
        for enforce_deg, clr, ang in [
            (True, config.min_edge_clearance, config.min_edge_angle_deg),
            (False, config.min_edge_clearance, config.min_edge_angle_deg),
            (False, config.min_edge_clearance * 0.6, 10.0),
            (False, 0.0, 0.0),
        ]:
            for _, u, v in pairs:
                if _can_add_edge(
                    u,
                    v,
                    positions,
                    edges,
                    adjacency,
                    clr,
                    ang,
                    config.max_node_degree,
                    enforce_degree=enforce_deg,
                ):
                    add_edge(u, v, "radial")
                    linked = True
                    break
            if linked:
                break
        if not linked:
            break

    # 3단계: Gabriel 조건 + 근접 평면 간선으로 고립 없이 풍부하게 이어진 타원형 연결망 형성
    max_link_len = config.min_node_distance * config.max_link_distance_ratio
    candidate_pairs: list[tuple[float, str, str]] = []
    for i in range(len(battle_ids)):
        u = battle_ids[i]
        pu = positions[u]
        for j in range(i + 1, len(battle_ids)):
            v = battle_ids[j]
            pv = positions[v]
            if abs(pu[0] - pv[0]) > max_link_len or abs(pu[1] - pv[1]) > max_link_len:
                continue
            d = _dist(pu, pv)
            if d <= max_link_len:
                candidate_pairs.append((d, u, v))
    candidate_pairs.sort(key=lambda item: item[0])

    extra_added = 0
    for d, u, v in candidate_pairs:
        mx = (positions[u][0] + positions[v][0]) * 0.5
        my = (positions[u][1] + positions[v][1]) * 0.5
        rad = d * 0.5 * config.gabriel_relax_factor

        is_gabriel = True
        for w, pw in positions.items():
            if w == u or w == v:
                continue
            if abs(pw[0] - mx) < rad and abs(pw[1] - my) < rad and _dist((mx, my), pw) < rad:
                is_gabriel = False
                break

        if not is_gabriel and rng.random() > config.extra_link_probability:
            continue

        if _can_add_edge(
            u,
            v,
            positions,
            edges,
            adjacency,
            config.min_edge_clearance,
            config.min_edge_angle_deg,
            config.max_node_degree,
        ):
            ru = math.hypot(*positions[u])
            rv = math.hypot(*positions[v])
            kind: Literal["branch", "ring"] = (
                "ring" if abs(ru - rv) < config.min_node_distance * 0.45 else "branch"
            )
            add_edge(u, v, kind)
            extra_added += 1

    # 소규모 맵(N >= 4)에서 순환/합류가 0개라면 가장 짧은 유효 쌍 1개를 보강한다.
    if len(battle_ids) >= 4 and extra_added == 0:
        for _, u, v in candidate_pairs:
            if _can_add_edge(
                u,
                v,
                positions,
                edges,
                adjacency,
                config.min_edge_clearance,
                config.min_edge_angle_deg,
                config.max_node_degree,
            ):
                add_edge(u, v, "ring")
                break

    return edges


def _compute_bfs_depths(
    node_ids: list[str],
    edges: list[RawEdge],
) -> dict[str, int]:
    adjacency: dict[str, list[str]] = {nid: [] for nid in node_ids}
    for u, v, _ in edges:
        adjacency[u].append(v)
        adjacency[v].append(u)

    depths: dict[str, int] = {"start": 0}
    queue: deque[str] = deque(["start"])
    while queue:
        cur = queue.popleft()
        for nxt in adjacency[cur]:
            if nxt not in depths:
                depths[nxt] = depths[cur] + 1
                queue.append(nxt)
    return depths


def _assign_monster_counts(
    battle_node_ids: list[str],
    depths: dict[str, int],
    total_question_count: int | None,
    rng: random.Random,
) -> dict[str, int]:
    counts: dict[str, int] = {}
    if total_question_count is not None:
        for nid in battle_node_ids:
            counts[nid] = MIN_MONSTERS_PER_NODE
        remaining = total_question_count - len(battle_node_ids)
        while remaining > 0:
            growable = [nid for nid in battle_node_ids if counts[nid] < MAX_MONSTERS_PER_NODE]
            chosen = rng.choice(growable)
            counts[chosen] += 1
            remaining -= 1
        return counts

    for nid in battle_node_ids:
        if depths.get(nid, 1) <= 1:
            counts[nid] = rng.choices([1, 2, 3], weights=[0.35, 0.45, 0.20], k=1)[0]
        else:
            counts[nid] = rng.choices([1, 2, 3], weights=[0.20, 0.45, 0.35], k=1)[0]
    return counts


def _normalize_world_coordinates(
    positions: dict[str, Point],
    config: WebLayoutConfig,
) -> tuple[WorldSize, dict[str, Point]]:
    """start가 월드 정중앙에 놓이도록 대칭 경계를 계산하고 양수 좌표로 평행이동한다."""
    max_abs_x = max(abs(x) for x, _ in positions.values())
    max_abs_y = max(abs(y) for _, y in positions.values())

    width = max(config.min_world_width, int(math.ceil((max_abs_x + config.world_padding) * 2)))
    height = max(config.min_world_height, int(math.ceil((max_abs_y + config.world_padding) * 2)))

    if width % 2 == 1:
        width += 1
    if height % 2 == 1:
        height += 1

    cx = width / 2.0
    cy = height / 2.0
    shifted = {
        nid: (round(cx + x, 1), round(cy + y, 1))
        for nid, (x, y) in positions.items()
    }
    return WorldSize(width=width, height=height), shifted


def generate_web_map(params: MapGenerationInput) -> GeneratedMapGraph:
    """중앙 start에서 전방위 360° 타원형으로 고르게 펼쳐지는 평면 연결망 탐험 지도를 생성한다."""
    resolved_seed = _normalize_seed(params.seed)
    config = params.config

    last_graph: GeneratedMapGraph | None = None
    for attempt in range(8):
        rng = random.Random(resolved_seed + attempt * 7919)
        positions = _place_elliptical_nodes(params.battle_node_count, config, rng)
        _relax_positions(positions, config)
        raw_edges = _build_elliptical_edges(positions, config, rng)

        depths = _compute_bfs_depths(list(positions.keys()), raw_edges)
        world, shifted = _normalize_world_coordinates(positions, config)

        battle_ids = [nid for nid in positions if nid != "start"]
        monster_counts = _assign_monster_counts(
            battle_ids, depths, params.total_question_count, rng
        )

        ordered_ids = ["start", *sorted(battle_ids, key=lambda nid: int(nid.split("-")[1]))]
        order_rank = {nid: idx for idx, nid in enumerate(ordered_ids)}

        nodes = [
            MapNode(
                id=nid,
                kind="start" if nid == "start" else "battle",
                depth=depths[nid],
                ring=depths[nid],
                x=shifted[nid][0],
                y=shifted[nid][1],
                monster_count=0 if nid == "start" else monster_counts[nid],
            )
            for nid in ordered_ids
        ]

        edges = []
        for u, v, kind in raw_edges:
            if (depths[u], order_rank[u]) <= (depths[v], order_rank[v]):
                edges.append(MapEdge(from_id=u, to_id=v, edge_kind=kind))
            else:
                edges.append(MapEdge(from_id=v, to_id=u, edge_kind=kind))

        graph = GeneratedMapGraph(
            world=world,
            start_node_id="start",
            seed=resolved_seed,
            nodes=nodes,
            edges=edges,
            total_battle_nodes=len(battle_ids),
            total_questions=sum(monster_counts.values()),
        )
        last_graph = graph

        report = validate_map_geometry(graph, config)
        if (
            report.is_connected
            and report.edge_crossings == 0
            and report.min_node_distance >= config.min_node_distance - 0.5
            and report.min_edge_clearance >= config.min_edge_clearance - 0.5
            and not report.out_of_bounds_node_ids
        ):
            return graph

    assert last_graph is not None
    return last_graph


def validate_map_geometry(
    graph: GeneratedMapGraph,
    config: WebLayoutConfig | None = None,
) -> GeometryReport:
    """생성된 지도의 연결성·노드 간격·간선 교차·이격·경계 포함 여부를 검증한다."""
    cfg = config or WebLayoutConfig()
    positions: dict[str, Point] = {node.id: (node.x, node.y) for node in graph.nodes}
    adjacency: dict[str, set[str]] = {node.id: set() for node in graph.nodes}
    for edge in graph.edges:
        adjacency[edge.from_id].add(edge.to_id)
        adjacency[edge.to_id].add(edge.from_id)

    visited: set[str] = {graph.start_node_id}
    queue: deque[str] = deque([graph.start_node_id])
    while queue:
        cur = queue.popleft()
        for nxt in adjacency[cur]:
            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)
    unreachable = [node.id for node in graph.nodes if node.id not in visited]

    node_list = graph.nodes
    min_pair_dist = float("inf")
    for i in range(len(node_list)):
        pi = positions[node_list[i].id]
        for j in range(i + 1, len(node_list)):
            d = _dist(pi, positions[node_list[j].id])
            if d < min_pair_dist:
                min_pair_dist = d

    crossings = 0
    edge_list = graph.edges
    for i in range(len(edge_list)):
        e1 = edge_list[i]
        p1, q1 = positions[e1.from_id], positions[e1.to_id]
        min_x1, max_x1 = (p1[0], q1[0]) if p1[0] < q1[0] else (q1[0], p1[0])
        min_y1, max_y1 = (p1[1], q1[1]) if p1[1] < q1[1] else (q1[1], p1[1])
        for j in range(i + 1, len(edge_list)):
            e2 = edge_list[j]
            if len({e1.from_id, e1.to_id, e2.from_id, e2.to_id}) < 4:
                continue
            p2, q2 = positions[e2.from_id], positions[e2.to_id]
            if (
                max(p2[0], q2[0]) < min_x1
                or min(p2[0], q2[0]) > max_x1
                or max(p2[1], q2[1]) < min_y1
                or min(p2[1], q2[1]) > max_y1
            ):
                continue
            if _segments_intersect(p1, q1, p2, q2):
                crossings += 1

    min_clearance = float("inf")
    for edge in edge_list:
        pa, pb = positions[edge.from_id], positions[edge.to_id]
        for node in node_list:
            if node.id in (edge.from_id, edge.to_id):
                continue
            c = _point_to_segment_distance(positions[node.id], pa, pb)
            if c < min_clearance:
                min_clearance = c

    pad = cfg.world_padding - 1.0
    out_of_bounds = [
        node.id
        for node in node_list
        if not (pad <= node.x <= graph.world.width - pad and pad <= node.y <= graph.world.height - pad)
    ]

    has_branch = any(
        len(neighbors) >= 3 for nid, neighbors in adjacency.items() if nid != graph.start_node_id
    ) or (len(adjacency[graph.start_node_id]) >= 2)
    has_cycle = len(edge_list) >= len(node_list)

    return GeometryReport(
        is_connected=len(unreachable) == 0,
        unreachable_node_ids=unreachable,
        min_node_distance=round(min_pair_dist, 2) if min_pair_dist != float("inf") else 0.0,
        edge_crossings=crossings,
        min_edge_clearance=round(min_clearance, 2) if min_clearance != float("inf") else float("inf"),
        out_of_bounds_node_ids=out_of_bounds,
        has_branch=has_branch,
        has_cycle=has_cycle,
    )
