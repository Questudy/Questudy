import pytest

from engine.game import (
    GameConfig,
    GameMap,
    GameRuleError,
    apply_action,
    build_result,
    build_snapshot,
    build_wrong_note,
    generate_map,
    new_play_state,
)
from engine.game.simulate import simulate, synthetic_source
from engine.samples import sample_question_set

# 프론트 목업(MapSnapshot)의 필드. 난이도를 지도 생성 때 고르게 바뀌어 section·difficulties는 뺐다 (팀 결정 2026-11-29).
MOCK_KEYS = {"id", "title", "world", "areas", "nodes", "edges", "player", "inventory", "session", "progress"}
MOCK_NODE_KEYS = {"id", "kind", "title", "x", "y", "areaId", "sequence", "description", "concepts", "monsterCount"}
MOCK_AREA_KEYS = {"id", "name", "documentId", "fileName", "documentTitle", "pages", "color", "dark", "light", "dx", "dy", "label", "nodeIds"}
MOCK_SESSION_KEYS = {"currentNodeId", "completed", "discovered", "reachable", "status"}


def act(game_map, state, **action):
    return apply_action(game_map, state, action).state


def right(game_map, qid):
    return game_map.questions[qid].answer_index


def wrong(game_map, qid):
    return (game_map.questions[qid].answer_index + 1) % 4


@pytest.fixture
def played():
    """a1-1: 첫 몬스터에 한 번 틀리고 맞힘, 둘째 몬스터는 PASS, 나머지는 한 번에 정답. 보상까지 받음."""
    game_map = generate_map([synthetic_source(24)], difficulty=3, seed=11, config=GameConfig(max_hp=99))
    state = act(game_map, new_play_state(game_map), type="move", node_id="a1-1")
    first = state.battle.current().question_id
    state = act(game_map, state, type="answer", choice_index=wrong(game_map, first))
    state = act(game_map, state, type="answer", choice_index=right(game_map, first))
    second = state.battle.current().question_id
    state = act(game_map, state, type="use_item", item="pass")
    while state.battle:
        state = act(game_map, state, type="answer", choice_index=right(game_map, state.battle.current().question_id))
    state = act(game_map, state, type="claim_reward", option_index=0)
    return game_map, state, first, second


def test_snapshot_matches_frontend_mock_contract_and_hides_undiscovered(small_map, fresh):
    snap = build_snapshot(small_map, fresh)
    assert MOCK_KEYS <= snap.keys()
    assert MOCK_SESSION_KEYS <= snap["session"].keys()
    assert all(MOCK_NODE_KEYS <= n.keys() for n in snap["nodes"])
    assert all(MOCK_AREA_KEYS <= a.keys() for a in snap["areas"])
    assert snap["difficulty"] == {"level": 2, "max": 3, "label": "중"}
    assert set(snap["inventory"]) == {"recovery", "pass"}
    expected_visible = ["start", *small_map.children("start")]
    expected_set = set(expected_visible)
    assert [n["id"] for n in snap["nodes"]] == expected_visible
    assert snap["edges"] == [
        {"from": e.source, "to": e.target}
        for e in small_map.edges
        if e.source in expected_set and e.target in expected_set
    ]
    assert len(snap["nodes"]) < len(small_map.nodes)  # 미발견 노드는 숨긴다
    assert snap["progress"]["total"] == len(small_map.battle_ids)  # 미발견 전투 노드도 분모
    start = snap["nodes"][0]
    assert (start["x"], start["y"]) == (snap["world"]["width"] / 2, snap["world"]["height"] / 2)
    assert snap["review"] is None and snap["session"]["phase"] == "explore"


def test_battle_view_shows_only_current_question(small_map, fresh):
    state = act(small_map, fresh, type="move", node_id="a1-1")
    battle = build_snapshot(small_map, state)["battle"]
    assert battle["currentSlot"] == 0 and battle["current"]["question"]["options"]
    assert 2 <= battle["total"] <= 3
    assert battle["enemies"][0]["status"] == "current"
    assert all(e["status"] == "waiting" and "question" not in e for e in battle["enemies"][1:])
    assert "answerIndex" not in str(battle) and "explanation" not in str(battle)
    # 처치하면 그 몬스터의 정답·해설이 공개되고 다음 몬스터가 current가 된다
    answer = right(small_map, state.battle.current().question_id)
    state = act(small_map, state, type="answer", choice_index=answer)
    battle = build_snapshot(small_map, state)["battle"]
    assert battle["enemies"][0]["status"] == "defeated" and battle["enemies"][0]["reveal"]["answerIndex"] == answer
    assert battle["currentSlot"] == 1


def test_failed_node_is_marked(make_map):
    game_map = make_map(24, seed=2)
    state = act(game_map, new_play_state(game_map), type="move", node_id="a1-1")
    state = state.model_copy(update={"hp": 1})
    state = act(game_map, state, type="answer", choice_index=wrong(game_map, state.battle.current().question_id))
    snap = build_snapshot(game_map, state)
    node = next(n for n in snap["nodes"] if n["id"] == "a1-1")
    assert node["status"] == "failed" and node["failures"] == 1 and not node["cleared"]
    assert snap["session"]["nodeFailures"] == {"a1-1": 1} and "a1-1" in snap["session"]["reachable"]
    result = build_result(game_map, state)
    assert result["nodeFailures"] == 1 and next(n for n in result["nodes"] if n["id"] == "a1-1")["status"] == "failed"


def test_result_lists_outcomes_and_hides_unresolved_answers(small_map, fresh):
    state = act(small_map, fresh, type="move", node_id="a1-1")
    state = act(small_map, state, type="answer", choice_index=right(small_map, state.battle.current().question_id))
    state = act(small_map, state, type="end_exploration")
    result = build_result(small_map, state)
    assert result["endReason"] == "user_ended" and result["difficulty"] == 2 and result["reviews"] == 0
    assert result["outcomes"]["first_try_correct"] == 1
    assert sum(result["outcomes"].values()) == sum(n.monster_count for n in small_map.nodes)
    questions = [q for n in result["nodes"] for q in n["questions"]]
    unresolved = [q for q in questions if q["outcome"] == "unresolved"]
    assert unresolved and all("reveal" not in q for q in unresolved)
    hidden = [n for n in result["nodes"] if n["status"] == "undiscovered"]
    assert hidden and all(n["questions"] == [] and n["questionCount"] >= 2 for n in hidden)


# --------------------------------------------------------------------------- 오답 노트
def test_wrong_note_is_only_for_cleared_nodes(small_map, fresh):
    with pytest.raises(GameRuleError) as err:
        build_wrong_note(small_map, fresh, "a1-1")
    assert err.value.code == "not_cleared"
    with pytest.raises(GameRuleError) as err:
        build_wrong_note(small_map, fresh, "nope")
    assert err.value.code == "unknown_node"
    assert build_wrong_note(small_map, fresh) == {"mapId": small_map.id, "nodeId": None, "total": 0, "nodes": []}
    # 전투 중인 노드의 문제도 노트에 나오지 않는다 (아직 풀 문제의 정답이 드러나므로)
    state = act(small_map, fresh, type="move", node_id="a1-1")
    state = act(small_map, state, type="answer", choice_index=wrong(small_map, state.battle.current().question_id))
    assert build_wrong_note(small_map, state)["total"] == 0


def test_wrong_note_collects_battle_wrong_answers_and_passes(played):
    game_map, state, first, second = played
    note = build_wrong_note(game_map, state, "a1-1")
    assert note["nodeId"] == "a1-1" and note["total"] == 2
    entries = {e["questionId"]: e for e in note["nodes"][0]["entries"]}
    assert set(entries) == {first, second}  # 한 번에 맞힌 문제는 빠진다
    assert entries[first]["wrongChoices"] == [wrong(game_map, first)] and entries[first]["outcome"] == "retry_correct"
    assert entries[second]["outcome"] == "passed" and entries[second]["wrongChoices"] == []
    assert entries[first]["reveal"]["answerIndex"] == right(game_map, first)
    node = next(n for n in build_snapshot(game_map, state)["nodes"] if n["id"] == "a1-1")
    assert node["cleared"] and node["reviewable"] and node["wrongNoteCount"] == 2


def test_review_mistakes_are_added_to_the_wrong_note(played):
    game_map, state, first, _ = played
    state = act(game_map, state, type="start_review", node_id="a1-1")
    snap = build_snapshot(game_map, state)
    assert snap["session"]["phase"] == "review" and snap["session"]["reachable"] == []
    assert snap["review"]["current"]["id"] == first and snap["review"]["total"] == game_map.node("a1-1").monster_count
    assert "answerIndex" not in str(snap["review"])  # 지금 문제의 정답은 숨긴다
    assert all(not n["reviewable"] for n in snap["nodes"])

    state = act(game_map, state, type="answer", choice_index=right(game_map, first))
    snap = build_snapshot(game_map, state)
    assert snap["review"]["solved"][0]["reveal"]["answerIndex"] == right(game_map, first)
    # 전투에서 한 번에 맞힌 문제를 복기에서 틀리면 오답 노트에 들어간다
    last = game_map.node("a1-1").question_ids[-1]
    while state.review:
        qid = state.review.current()
        if qid == last:
            state = act(game_map, state, type="answer", choice_index=wrong(game_map, qid))
        state = act(game_map, state, type="answer", choice_index=right(game_map, qid))
    entries = {e["questionId"]: e for e in build_wrong_note(game_map, state, "a1-1")["nodes"][0]["entries"]}
    assert entries[last]["reviewWrongChoices"] == [wrong(game_map, last)] and entries[last]["wrongChoices"] == []
    assert entries[first]["reviewCount"] == 1 and entries[first]["reviewWrongChoices"] == []
    result = build_result(game_map, state)
    assert result["reviews"] == game_map.node("a1-1").monster_count


def test_wrong_note_after_the_map_has_ended_and_without_node_filter(played):
    game_map, state, *_ = played
    state = act(game_map, state, type="end_exploration")
    note = build_wrong_note(game_map, state)
    assert [n["nodeId"] for n in note["nodes"]] == ["a1-1"] and note["total"] == 2
    snap = build_snapshot(game_map, state)
    assert snap["session"]["phase"] == "ended"
    assert next(n for n in snap["nodes"] if n["id"] == "a1-1")["reviewable"]


def test_excluded_questions_are_left_out_of_the_wrong_note():
    game_map = generate_map([synthetic_source(24)], difficulty=3, seed=11, config=GameConfig(max_hp=99))
    state = act(game_map, new_play_state(game_map), type="move", node_id="a1-1")
    qid = state.battle.current().question_id
    state = act(game_map, state, type="answer", choice_index=wrong(game_map, qid))
    state = act(game_map, state, type="exclude_question", reason="정답이 두 개")
    while state.battle:
        state = act(game_map, state, type="answer", choice_index=right(game_map, state.battle.current().question_id))
    assert build_wrong_note(game_map, state, "a1-1")["total"] == 0


def test_sample_ai_output_builds_playable_map():
    game_map = generate_map([sample_question_set()], difficulty=2, seed=7)
    restored = GameMap.model_validate_json(game_map.model_dump_json())
    snap = build_snapshot(restored, new_play_state(restored))
    assert snap["areas"][0]["documentId"] == "sample-os"
    assert snap["areas"][0]["documentTitle"] == "[샘플] 운영체제 프로세스 관리"
    assert sum(n.monster_count for n in game_map.nodes) == 24  # 샘플 24문제를 모두 쓴다


def test_simulation_runs():
    summary = simulate(knowledge=1.0, runs=5, questions=20)
    assert summary.completion_rate == 1.0 and summary.mean_wrong == 0 and summary.mean_failures == 0
