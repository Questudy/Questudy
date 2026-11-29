import math

import pytest

from engine.game import (
    GameMap,
    GameConfig,
    MapGenerationError,
    NodeKind,
    generate_map,
    validate_map,
)
from engine.game.simulate import synthetic_source


@pytest.mark.parametrize("questions", [2, 3, 5, 13, 24, 31, 60])
@pytest.mark.parametrize("seed", range(15))
def test_generated_maps_satisfy_structure_rules(questions, seed):
    game_map = generate_map([synthetic_source(questions)], difficulty=2, seed=seed)
    assert validate_map(game_map) == []
    battles = [game_map.node(i) for i in game_map.battle_ids]
    config = game_map.config
    assert config.min_battle_nodes_per_area <= len(battles) <= config.max_battle_nodes_per_area
    assert sum(n.monster_count for n in battles) <= questions
    for node in game_map.nodes:
        assert node.kind in (NodeKind.START, NodeKind.BATTLE)  # 난이도 선택 노드 없음
        if node.kind != NodeKind.START:
            assert game_map.parents(node.id), node.id
        assert 0 <= node.x <= config.world_width and 0 <= node.y <= config.world_height


@pytest.mark.parametrize("questions", range(2, 40))
def test_two_or_three_monsters_per_node_and_every_question_used_below_the_cap(questions):
    game_map = generate_map([synthetic_source(questions)], difficulty=2, seed=questions)
    battles = [game_map.node(i) for i in game_map.battle_ids]
    assert all(2 <= n.monster_count <= 3 for n in battles)
    assert all(len(n.question_ids) == n.monster_count == len(n.enemy_kinds) for n in battles)
    used = [q for n in battles for q in n.question_ids]
    assert len(used) == len(set(used))  # 문제는 노드 하나에만 배정
    if len(battles) < game_map.config.max_battle_nodes_per_area:
        assert len(used) == questions
        assert game_map.areas[0].spare_question_ids == []


def test_spare_questions_are_kept_when_the_node_cap_is_hit():
    game_map = generate_map([synthetic_source(60)], difficulty=2, seed=1)
    area = game_map.areas[0]
    used = {q for n in game_map.nodes for q in n.question_ids}
    assert len(game_map.battle_ids) == GameConfig().max_battle_nodes_per_area
    assert len(area.spare_question_ids) == 60 - len(used) > 0
    assert set(area.spare_question_ids).isdisjoint(used)
    assert set(area.spare_question_ids) <= set(game_map.questions)


def test_minimum_map_is_one_node_with_two_monsters():
    game_map = generate_map([synthetic_source(2)], difficulty=1, seed=1)
    assert [n.kind for n in game_map.nodes] == [NodeKind.START, NodeKind.BATTLE]
    assert game_map.node(game_map.battle_ids[0]).monster_count == 2


def test_insufficient_questions_stops_generation():
    with pytest.raises(MapGenerationError) as err:
        generate_map([synthetic_source(1)], difficulty=2)
    assert err.value.code == "insufficient_questions"
    assert err.value.detail == {"document_id": "sim", "count": 1, "needed": 2}


@pytest.mark.parametrize("level", [1, 2, 3])
def test_difficulty_is_chosen_at_map_creation(level):
    game_map = generate_map([synthetic_source(12)], difficulty=level, seed=1)
    assert game_map.difficulty == level
    restored = type(game_map).model_validate_json(game_map.model_dump_json())
    assert restored.difficulty == level


@pytest.mark.parametrize(("value", "code"), [(None, "difficulty_required"), (0, "invalid_difficulty"), (4, "invalid_difficulty"), (5.5, "invalid_difficulty"), ("5", "invalid_difficulty"), ("최상", "invalid_difficulty"), (True, "invalid_difficulty")])
def test_difficulty_must_be_one_of_three_levels(value, code):
    with pytest.raises(MapGenerationError) as err:
        generate_map([synthetic_source(12)], difficulty=value)
    assert err.value.code == code


def test_difficulty_can_come_with_the_question_json():
    source = synthetic_source(12)
    source.difficulty_level = 3
    assert generate_map([source], seed=1).difficulty == 3
    assert generate_map([source], difficulty=1, seed=1).difficulty == 1  # 직접 고른 값이 우선
    other = synthetic_source(12, document_id="other")
    other.difficulty_level = 2
    with pytest.raises(MapGenerationError) as err:
        generate_map([source, other])
    assert err.value.code == "difficulty_mismatch"
    assert generate_map([source, other], difficulty=2, seed=1).difficulty == 2


def test_map_size_shrinks_with_fewer_questions_and_is_capped():
    sizes = [len(generate_map([synthetic_source(n)], difficulty=2, seed=0).battle_ids) for n in (4, 10, 200)]
    assert sizes[0] < sizes[1] <= sizes[2] == GameConfig().max_battle_nodes_per_area


def test_questions_follow_page_order_from_the_center():
    game_map = generate_map([synthetic_source(24)], difficulty=2, seed=5)
    battles = sorted((game_map.node(i) for i in game_map.battle_ids), key=lambda n: (n.depth, n.sequence))
    first_pages = [game_map.questions[n.question_ids[0]].source_page for n in battles]
    assert first_pages == sorted(first_pages)


def test_start_opens_multiple_directions_in_elliptical_web():
    game_map = generate_map([synthetic_source(24)], difficulty=2, seed=2)
    entrances = game_map.children("start")
    assert 3 <= len(entrances) <= 5
    assert "a1-1" in entrances
    assert all("start" in game_map.parents(nid) for nid in entrances)


def test_multiple_sources_merge_into_unified_elliptical_web():
    sources = [synthetic_source(8, document_id=f"doc{i}") for i in range(4)]
    game_map = generate_map(sources, difficulty=2, seed=2)
    assert validate_map(game_map) == []
    assert len(game_map.areas) == 4
    assert all(len(a.node_ids) >= 1 for a in game_map.areas)
    # 초기 버전은 복수 자료도 영역 격리 없이 전방위 타원형 평면 연결망으로 통합 배치한다
    assert sum(len(a.node_ids) for a in game_map.areas) == len(game_map.battle_ids)


def test_branching_and_merging_occur():
    merges = branches = 0
    for seed in range(20):
        game_map = generate_map([synthetic_source(24)], difficulty=2, seed=seed)
        merges += sum(len(game_map.parents(i)) > 1 for i in game_map.battle_ids)
        branches += sum(len(game_map.children(n.id)) > 1 for n in game_map.nodes if n.kind != NodeKind.START)
    assert merges > 0 and branches > 0


def test_same_seed_same_map_and_json_round_trip():
    a = generate_map([synthetic_source(12)], difficulty=2, seed=9)
    b = generate_map([synthetic_source(12)], difficulty=2, seed=9)
    assert a.model_dump() == b.model_dump()
    restored = type(a).model_validate_json(a.model_dump_json())
    assert restored.children("start") == a.children("start")
    assert validate_map(restored) == []


def test_total_cap_across_areas():
    config = GameConfig(max_battle_nodes_total=10)
    sources = [synthetic_source(30, document_id=f"d{i}") for i in range(3)]
    game_map = generate_map(sources, difficulty=2, seed=1, config=config)
    assert len(game_map.battle_ids) <= 10
    assert validate_map(game_map) == []


def test_validate_map_reports_broken_monster_counts():
    game_map = generate_map([synthetic_source(12)], difficulty=2, seed=1)
    node = game_map.node("a1-1")
    node.question_ids = node.question_ids[:1]
    assert validate_map(game_map)


@pytest.mark.parametrize(("label", "level"), [("하", 1), ("중", 2), ("상", 3)])
def test_difficulty_accepts_korean_labels(label, level):
    assert generate_map([synthetic_source(12)], difficulty=label, seed=1).difficulty == level


@pytest.mark.parametrize(("old", "new"), [(1, 1), (3, 1), (5, 2), (7, 2), (8, 3), (10, 3)])
def test_maps_saved_with_old_1_to_10_difficulty_still_load(old, new):
    data = generate_map([synthetic_source(12)], difficulty=1, seed=1).model_dump(mode="json")
    data.update(version=2, difficulty=old)
    restored = GameMap.model_validate(data)
    assert restored.difficulty == new and restored.version == 3
