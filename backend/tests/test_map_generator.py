from pydantic import ValidationError
import pytest

from backend.map_generator import (
    MAX_BATTLE_NODES,
    MapGenerationInput,
    WebLayoutConfig,
    generate_web_map,
    validate_map_geometry,
)


def test_single_battle_node_map() -> None:
    graph = generate_web_map(MapGenerationInput(battle_node_count=1, seed=42))

    assert graph.start_node_id == "start"
    assert graph.total_battle_nodes == 1
    assert len(graph.nodes) == 2
    assert len(graph.edges) == 1

    start = graph.nodes[0]
    battle = graph.nodes[1]
    assert start.id == "start"
    assert start.kind == "start"
    assert start.monster_count == 0
    assert start.x == graph.world.width / 2
    assert start.y == graph.world.height / 2

    assert battle.kind == "battle"
    assert battle.depth == 1
    assert 1 <= battle.monster_count <= 3
    assert graph.total_questions == battle.monster_count

    report = validate_map_geometry(graph)
    assert report.is_connected
    assert report.edge_crossings == 0
    assert not report.out_of_bounds_node_ids


@pytest.mark.parametrize("battle_node_count", [2, 3, 4, 5, 8, 12, 20, 30, 50, 100])
@pytest.mark.parametrize("seed", [1, 42, 777])
def test_geometry_and_topology_invariants_across_sizes_and_seeds(
    battle_node_count: int,
    seed: int,
) -> None:
    config = WebLayoutConfig()
    graph = generate_web_map(
        MapGenerationInput(
            battle_node_count=battle_node_count,
            seed=seed,
            config=config,
        )
    )

    assert graph.total_battle_nodes == battle_node_count
    assert len(graph.nodes) == battle_node_count + 1

    node_ids = [node.id for node in graph.nodes]
    assert len(node_ids) == len(set(node_ids))
    start = next(node for node in graph.nodes if node.id == "start")
    assert start.x == graph.world.width / 2
    assert start.y == graph.world.height / 2

    undirected_edges: set[tuple[str, str]] = set()
    for edge in graph.edges:
        assert edge.from_id != edge.to_id
        pair = (min(edge.from_id, edge.to_id), max(edge.from_id, edge.to_id))
        assert pair not in undirected_edges
        undirected_edges.add(pair)

    battle_nodes = [node for node in graph.nodes if node.kind == "battle"]
    assert all(1 <= node.monster_count <= 3 for node in battle_nodes)
    assert graph.total_questions == sum(node.monster_count for node in battle_nodes)

    report = validate_map_geometry(graph, config)
    assert report.is_connected, f"unreachable: {report.unreachable_node_ids}"
    assert report.edge_crossings == 0
    assert report.min_node_distance >= config.min_node_distance - 0.5
    assert report.min_edge_clearance >= config.min_edge_clearance - 0.5
    assert not report.out_of_bounds_node_ids

    if battle_node_count >= 3:
        assert report.has_branch
    if battle_node_count >= 4:
        assert report.has_cycle


def test_elliptical_connectivity_density_for_medium_and_large_maps() -> None:
    for count in (30, 50, 100):
        graph = generate_web_map(MapGenerationInput(battle_node_count=count, seed=300 + count))
        avg_degree = (2 * len(graph.edges)) / len(graph.nodes)
        kinds = {edge.edge_kind for edge in graph.edges}

        assert avg_degree >= 3.2
        assert "radial" in kinds
        assert "branch" in kinds


def test_deterministic_seed_and_string_seed() -> None:
    g1 = generate_web_map(MapGenerationInput(battle_node_count=30, seed="questudy-elliptical"))
    g2 = generate_web_map(MapGenerationInput(battle_node_count=30, seed="questudy-elliptical"))
    g3 = generate_web_map(MapGenerationInput(battle_node_count=30, seed="another-seed"))

    assert g1.model_dump() == g2.model_dump()
    assert g1.seed == g2.seed
    assert [(n.x, n.y) for n in g1.nodes] != [(n.x, n.y) for n in g3.nodes]


@pytest.mark.parametrize(
    ("battle_node_count", "total_questions"),
    [(5, 5), (5, 10), (5, 15), (30, 60), (50, 150)],
)
def test_exact_total_question_distribution(
    battle_node_count: int,
    total_questions: int,
) -> None:
    graph = generate_web_map(
        MapGenerationInput(
            battle_node_count=battle_node_count,
            total_question_count=total_questions,
            seed=2026,
        )
    )
    battle_nodes = [node for node in graph.nodes if node.kind == "battle"]
    assert graph.total_questions == total_questions
    assert sum(node.monster_count for node in battle_nodes) == total_questions
    assert all(1 <= node.monster_count <= 3 for node in battle_nodes)


def test_invalid_inputs_rejected() -> None:
    with pytest.raises(ValidationError):
        MapGenerationInput(battle_node_count=0)

    with pytest.raises(ValidationError):
        MapGenerationInput(battle_node_count=MAX_BATTLE_NODES + 1)

    with pytest.raises(ValidationError):
        MapGenerationInput(battle_node_count=5, total_question_count=4)

    with pytest.raises(ValidationError):
        MapGenerationInput(battle_node_count=5, total_question_count=16)
