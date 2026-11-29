import pytest

from engine.game import (
    GameConfig,
    GameRuleError,
    ItemKind,
    NodeKind,
    PlayState,
    PlayStatus,
    QuestionOutcome,
    apply_action,
    generate_map,
    new_play_state,
    progress,
    reachable_nodes,
    roll_reward,
)
from engine.game.simulate import synthetic_source


def act(game_map, state, **action):
    return apply_action(game_map, state, action)


def first_battle(game_map, state):
    return next(n for n in reachable_nodes(game_map, state) if game_map.node(n).kind == NodeKind.BATTLE and n not in state.completed)


def enter_battle(game_map, state, node_id=None):
    node_id = node_id or first_battle(game_map, state)
    return act(game_map, state, type="move", node_id=node_id).state


def current_answer(game_map, state):
    """지금 문제를 내는 몬스터의 정답."""
    return game_map.questions[state.battle.current().question_id].answer_index


def current_wrong(game_map, state):
    return (current_answer(game_map, state) + 1) % 4


def answer(game_map, state, correct=True):
    choice = current_answer(game_map, state) if correct else current_wrong(game_map, state)
    return act(game_map, state, type="answer", choice_index=choice)


def battle_map(count, seed=0, **config):
    """첫 전투 노드의 몬스터 수가 count(2 또는 3)인 지도를 찾아 그 전투에 들어간다."""
    for s in range(seed, seed + 500):
        game_map = generate_map([synthetic_source(24)], difficulty=2, seed=s, config=GameConfig(**config))
        state = new_play_state(game_map)
        for node_id in reachable_nodes(game_map, state):
            node = game_map.node(node_id)
            if node.kind == NodeKind.BATTLE and node.monster_count == count:
                return game_map, enter_battle(game_map, state, node_id)
    raise AssertionError("지도를 찾지 못했습니다")


def win(game_map, state):
    while state.battle:
        if state.hp <= 1 and state.inventory[ItemKind.RECOVERY]:
            state = act(game_map, state, type="use_item", item="recovery").state
        state = answer(game_map, state).state
    return state


def clear(game_map, state, node_id=None):
    """노드 하나를 클리어하고 보상까지 받는다."""
    state = win(game_map, enter_battle(game_map, state, node_id))
    if state.pending_reward:
        state = act(game_map, state, type="claim_reward", option_index=0).state
    return state


def test_initial_state(small_map, fresh):
    config = small_map.config
    expected_visible = ["start", *small_map.children("start")]
    assert fresh.hp == fresh.max_hp == config.max_hp
    assert fresh.inventory == {ItemKind.RECOVERY: 1, ItemKind.PASS: 1}
    assert fresh.discovered == expected_visible
    assert reachable_nodes(small_map, fresh) == expected_visible
    assert progress(small_map, fresh)["completed"] == 0
    assert all(n.kind != "gate" for n in small_map.nodes)  # 지도 안에서 난이도를 고르지 않는다


def test_hidden_nodes_cannot_be_entered(small_map, fresh):
    battle = next(i for i in small_map.battle_ids if i not in fresh.discovered)
    with pytest.raises(GameRuleError) as err:
        act(small_map, fresh, type="move", node_id=battle)
    assert err.value.code == "node_hidden"
    with pytest.raises(GameRuleError) as err:
        act(small_map, fresh, type="move", node_id="nope")
    assert err.value.code == "unknown_node"


def test_choose_difficulty_action_no_longer_exists(small_map, fresh):
    import pydantic

    with pytest.raises(pydantic.ValidationError):
        act(small_map, fresh, type="choose_difficulty", node_id="a1-1", difficulty="중")


def test_entering_battle_spawns_two_or_three_monsters_with_node_questions(small_map, fresh):
    state = enter_battle(small_map, fresh)
    node = small_map.node(state.battle.node_id)
    assert [e.question_id for e in state.battle.enemies] == node.question_ids
    assert 2 <= len(state.battle.enemies) <= 3
    with pytest.raises(GameRuleError) as err:
        act(small_map, state, type="move", node_id="start")
    assert err.value.code == "in_battle"
    assert state.battle.current().slot == 0


def test_monsters_ask_one_at_a_time_in_order():
    game_map, state = battle_map(3)
    hp = state.hp
    assert state.battle.current().slot == 0
    # 정답 → 그 몬스터 처치 → 다음 몬스터 출제
    result = answer(game_map, state)
    assert [e["type"] for e in result.events] == ["answer_judged", "enemy_defeated", "next_enemy"]
    assert result.events[-1]["enemySlot"] == 1
    state = result.state
    assert state.battle.current().slot == 1 and state.hp == hp
    # 오답 → HP -1, 같은 몬스터가 같은 문제를 다시 낸다
    question_id = state.battle.current().question_id
    wrong = current_wrong(game_map, state)
    result = act(game_map, state, type="answer", choice_index=wrong)
    assert [e["type"] for e in result.events] == ["answer_judged", "player_damaged"]
    assert result.events[1] == {"type": "player_damaged", "amount": 1, "hp": hp - 1, "enemySlot": 1}
    assert "reveal" not in result.events[0]  # 오답 때는 정답을 알려 주지 않는다
    state = result.state
    assert state.battle.current().slot == 1 and state.battle.current().question_id == question_id
    with pytest.raises(GameRuleError) as err:
        act(game_map, state, type="answer", choice_index=wrong)
    assert err.value.code == "choice_already_tried"
    # 정답 → 다음 몬스터, 마지막 몬스터까지 처치하면 승리
    state = answer(game_map, state).state
    assert state.records[question_id].outcome == QuestionOutcome.RETRY
    assert state.battle.current().slot == 2
    result = answer(game_map, state)
    assert [e["type"] for e in result.events][:3] == ["answer_judged", "enemy_defeated", "battle_won"]
    assert result.state.battle is None and result.state.hp == hp - 1


def test_answer_can_only_target_the_current_monster():
    game_map, state = battle_map(2)
    with pytest.raises(GameRuleError) as err:
        act(game_map, state, type="answer", enemy_slot=1, choice_index=0)
    assert err.value.code == "not_current_enemy"
    result = act(game_map, state, type="answer", enemy_slot=0, choice_index=current_answer(game_map, state))
    assert result.events[0]["correct"] is True


def test_victory_reveals_children_and_requires_reward_choice():
    game_map, state = battle_map(2)
    node_id = state.battle.node_id
    state = answer(game_map, state).state
    result = answer(game_map, state)
    state = result.state
    types = [e["type"] for e in result.events]
    assert types[:3] == ["answer_judged", "enemy_defeated", "battle_won"] and types[-1] == "reward_offered"
    assert node_id in state.completed and state.battle is None
    assert set(game_map.children(node_id)) <= set(state.discovered)
    assert all(state.records[q].outcome == QuestionOutcome.FIRST_TRY for q in game_map.node(node_id).question_ids)
    assert state.pending_reward == roll_reward(game_map, node_id)
    assert reachable_nodes(game_map, state) == []
    with pytest.raises(GameRuleError) as err:
        act(game_map, state, type="move", node_id="start")
    assert err.value.code == "reward_pending"

    option = state.pending_reward.options[1]
    before = state.inventory[option.item]
    state = act(game_map, state, type="claim_reward", option_index=1).state
    assert state.inventory[option.item] == before + option.quantity and state.pending_reward is None
    with pytest.raises(GameRuleError) as err:
        act(game_map, state, type="claim_reward", option_index=0)
    assert err.value.code == "no_reward"


def test_reward_options_are_distinct_and_not_always_recovery():
    game_map = generate_map([synthetic_source(24)], difficulty=2, seed=0)
    offers = [roll_reward(game_map, n) for n in game_map.battle_ids]
    offers += [roll_reward(generate_map([synthetic_source(6)], difficulty=2, seed=s), "a1-1") for s in range(200)]
    assert all(len(set(o.options)) == len(o.options) == 2 for o in offers)
    assert any(all(opt.item != ItemKind.RECOVERY for opt in o.options) for o in offers)


def test_pass_skips_current_monster_and_reveals_answer():
    game_map, state = battle_map(2)
    hp = state.hp
    first_question = state.battle.current().question_id
    result = act(game_map, state, type="use_item", item="pass")
    state = result.state
    assert state.hp == hp and state.inventory[ItemKind.PASS] == 0
    assert state.battle.enemy(0).status == "passed" and state.battle.current().slot == 1
    assert result.events[0]["reveal"]["answerIndex"] == game_map.questions[first_question].answer_index
    assert result.events[-1]["type"] == "next_enemy"
    assert state.records[first_question].outcome == QuestionOutcome.PASSED
    with pytest.raises(GameRuleError) as err:
        act(game_map, state, type="use_item", item="pass")
    assert err.value.code == "no_item"
    # PASS로 마지막 몬스터를 넘겨도 정상 클리어
    state = state.model_copy(update={"inventory": {ItemKind.RECOVERY: 0, ItemKind.PASS: 1}})
    state = act(game_map, state, type="use_item", item="pass").state
    assert state.battle is None and state.pending_reward is not None


def test_pass_requires_battle(small_map, fresh):
    with pytest.raises(GameRuleError) as err:
        act(small_map, fresh, type="use_item", item="pass")
    assert err.value.code == "not_in_battle"


def test_recovery_caps_at_max_and_rejects_full_hp(small_map, fresh):
    with pytest.raises(GameRuleError) as err:
        act(small_map, fresh, type="use_item", item="recovery")
    assert err.value.code == "hp_full"
    hurt = fresh.model_copy(update={"hp": fresh.max_hp - 1})
    result = act(small_map, hurt, type="use_item", item="recovery")
    assert result.state.hp == fresh.max_hp and result.events[0]["healed"] == 1
    assert result.state.inventory[ItemKind.RECOVERY] == 0


def test_exclude_question_moves_on_and_keeps_damage():
    game_map, state = battle_map(2)
    state = answer(game_map, state, correct=False).state
    hp = state.hp
    first_question = state.battle.current().question_id
    state = act(game_map, state, type="exclude_question", reason="  보기가 모호함 ").state
    record = state.records[first_question]
    assert record.outcome == QuestionOutcome.EXCLUDED and record.exclude_reason == "보기가 모호함"
    assert state.hp == hp and state.battle.current().slot == 1  # 받은 피해는 그대로, 다음 몬스터로
    state = act(game_map, state, type="exclude_question").state
    assert state.battle is None and state.pending_reward is not None  # 제외만으로도 클리어


def test_hp_zero_fails_only_that_node_and_map_continues():
    game_map, state = battle_map(3)
    came_from = state.battle.entered_from
    node_id = state.battle.node_id
    first_question = state.battle.current().question_id
    state = answer(game_map, state).state  # 첫 몬스터는 처치
    second_question = state.battle.current().question_id
    state = state.model_copy(update={"hp": 1})
    wrong = current_wrong(game_map, state)
    result = act(game_map, state, type="answer", choice_index=wrong)
    state = result.state
    assert result.events[-1] == {"type": "battle_lost", "nodeId": node_id, "failures": 1, "returnedTo": came_from, "hp": state.max_hp}
    assert state.status == PlayStatus.ACTIVE and state.battle is None
    assert state.current_node_id == came_from and state.hp == state.max_hp
    assert state.node_failures == {node_id: 1} and node_id not in state.completed
    assert node_id in reachable_nodes(game_map, state)
    assert state.records[first_question].outcome == QuestionOutcome.FIRST_TRY

    # 재도전: 처치한 몬스터는 나오지 않고, 못 푼 몬스터부터 다시 출제. 이전 오답 기록은 남는다
    result = act(game_map, state, type="move", node_id=node_id)
    state = result.state
    assert result.events[-1]["attempt"] == 2 and result.events[-1]["currentSlot"] == 1
    assert [e.slot for e in state.battle.enemies] == [1, 2]
    assert state.records[second_question].attempts == [wrong]
    state = win(game_map, state)
    assert node_id in state.completed
    assert state.records[second_question].outcome == QuestionOutcome.RETRY


def test_hp_after_failure_setting():
    game_map, state = battle_map(2, hp_after_failure=4)
    state = state.model_copy(update={"hp": 1})
    state = answer(game_map, state, correct=False).state
    assert state.hp == 4 and state.battle is None


def test_wrong_answer_damage_setting():
    game_map, state = battle_map(2, wrong_answer_damage=2)
    hp = state.hp
    assert answer(game_map, state, correct=False).state.hp == hp - 2


def test_correct_answer_at_one_hp_is_safe():
    game_map, state = battle_map(2)
    state = state.model_copy(update={"hp": 1})
    state = answer(game_map, state).state
    assert state.hp == 1 and state.battle is not None


def test_full_map_completion_and_pass_through_cleared_nodes():
    game_map = generate_map([synthetic_source(24)], difficulty=2, seed=11, config=GameConfig(max_hp=99))
    state = new_play_state(game_map)
    first = first_battle(game_map, state)
    state = win(game_map, enter_battle(game_map, state, first))
    state = act(game_map, state, type="claim_reward", option_index=0).state
    # 클리어한 노드는 재전투 없이 통과
    state = act(game_map, state, type="move", node_id="start").state
    result = act(game_map, state, type="move", node_id=first)
    assert result.state.battle is None and [e["type"] for e in result.events] == ["moved"]
    state = result.state
    while state.active:
        target = first_battle(game_map, state)
        state = win(game_map, enter_battle(game_map, state, target))
        if state.pending_reward:
            state = act(game_map, state, type="claim_reward", option_index=0).state
    assert state.status == PlayStatus.COMPLETED and state.pending_reward is None
    assert progress(game_map, state) == {"completed": len(game_map.battle_ids), "total": len(game_map.battle_ids), "percent": 100.0}


def test_merge_node_opens_after_clearing_one_parent():
    for seed in range(100):
        game_map = generate_map([synthetic_source(24)], difficulty=2, seed=seed, config=GameConfig(max_hp=99))
        merge = next((i for i in game_map.battle_ids if len(game_map.parents(i)) > 1 and all(game_map.node(p).kind == NodeKind.BATTLE for p in game_map.parents(i))), None)
        if not merge:
            continue
        state = new_play_state(game_map)
        parent = game_map.parents(merge)[0]
        # parent까지 가는 경로를 클리어한다
        path = [parent]
        while game_map.node(path[-1]).kind == NodeKind.BATTLE:
            path.append(game_map.parents(path[-1])[0])
        for node_id in reversed(path[:-1]):
            state = win(game_map, enter_battle(game_map, state, node_id))
            if state.pending_reward:
                state = act(game_map, state, type="claim_reward", option_index=0).state
        other_parents = [p for p in game_map.parents(merge) if p != parent]
        assert not set(other_parents) & set(state.completed)
        assert merge in reachable_nodes(game_map, state)
        return
    pytest.skip("합류 노드가 있는 지도를 찾지 못함")


def test_end_exploration_finishes_even_during_battle():
    game_map, state = battle_map(2)
    state = act(game_map, state, type="end_exploration").state
    assert state.status == PlayStatus.ENDED and state.battle is None
    assert reachable_nodes(game_map, state) == []


def test_actions_do_not_mutate_input_and_increment_revision(small_map, fresh):
    before = fresh.model_dump()
    result = act(small_map, fresh, type="move", node_id="a1-1")
    assert fresh.model_dump() == before
    assert result.state.revision == fresh.revision + 1
    assert fresh.battle is None and result.state.battle is not None


def test_saved_state_resumes_mid_battle_after_last_completed_turn():
    game_map, state = battle_map(3)
    state = answer(game_map, state).state
    state = answer(game_map, state, correct=False).state
    state = act(game_map, state, type="use_item", item="recovery").state
    saved = state.model_dump_json()
    restored = PlayState.model_validate_json(saved)
    assert restored == state and restored.battle.current().slot == 1
    assert restored.inventory[ItemKind.RECOVERY] == 0  # 사용한 아이템은 되돌아가지 않는다
    a = answer(game_map, state)
    b = answer(game_map, restored)
    assert a.state == b.state and a.events == b.events


def test_state_of_another_map_is_rejected(small_map, fresh, make_map):
    other = make_map(seed=99)
    with pytest.raises(GameRuleError) as err:
        act(other, fresh, type="end_exploration")
    assert err.value.code == "map_mismatch"


# --------------------------------------------------------------------------- 복기 모드
def test_review_requires_a_cleared_battle_node(small_map, fresh):
    for node_id in ("start", "a1-1"):
        with pytest.raises(GameRuleError) as err:
            act(small_map, fresh, type="start_review", node_id=node_id)
        assert err.value.code == "not_cleared"
    with pytest.raises(GameRuleError) as err:
        act(small_map, fresh, type="end_review")
    assert err.value.code == "not_in_review"


def test_review_replays_node_questions_without_touching_progress():
    game_map = generate_map([synthetic_source(24)], difficulty=2, seed=11, config=GameConfig(max_hp=99))
    state = new_play_state(game_map)
    state = answer(game_map, enter_battle(game_map, state, "a1-1"), correct=False).state  # 전투 오답 1회
    state = act(game_map, win(game_map, state), type="claim_reward", option_index=0).state
    state = act(game_map, state, type="move", node_id="start").state
    hp, inventory, records = state.hp, dict(state.inventory), state.model_dump()["records"]
    completed, turn = list(state.completed), state.turn
    node = game_map.node("a1-1")

    result = act(game_map, state, type="start_review", node_id="a1-1")
    assert [e["type"] for e in result.events] == ["moved", "review_started"]  # 그 노드로 가서 복기한다
    state = result.state
    assert state.current_node_id == "a1-1" and state.battle is None
    assert state.review.question_ids == node.question_ids and state.review.current() == node.question_ids[0]
    assert reachable_nodes(game_map, state) == []

    # 오답: HP가 줄지 않고 같은 문제를 다시 고른다
    q0 = game_map.questions[node.question_ids[0]]
    wrong = (q0.answer_index + 1) % 4
    result = act(game_map, state, type="answer", choice_index=wrong)
    assert result.events == [{"type": "review_answer", "questionId": q0.id, "choiceIndex": wrong, "correct": False}]
    state = result.state
    assert state.hp == hp and state.review.tried == [wrong]
    with pytest.raises(GameRuleError) as err:
        act(game_map, state, type="answer", choice_index=wrong)
    assert err.value.code == "choice_already_tried"

    # 정답 → 다음 문제. 마지막 문제까지 풀면 복기 완료
    result = act(game_map, state, type="answer", choice_index=q0.answer_index)
    assert [e["type"] for e in result.events] == ["review_answer", "review_next"]
    assert result.events[0]["reveal"]["answerIndex"] == q0.answer_index and result.events[0]["firstTry"] is False
    state = result.state
    for qid in node.question_ids[1:]:
        result = act(game_map, state, type="answer", choice_index=game_map.questions[qid].answer_index)
        state = result.state
    assert result.events[-1] == {"type": "review_completed", "nodeId": "a1-1", "total": node.monster_count, "firstTry": node.monster_count - 1}
    assert state.review is None
    assert (state.review_log[0].question_id, state.review_log[0].attempts) == (q0.id, [wrong, q0.answer_index])
    assert [e.first_try for e in state.review_log] == [False] + [True] * (node.monster_count - 1)

    # 진행 기록은 그대로
    assert state.hp == hp and dict(state.inventory) == inventory
    assert state.model_dump()["records"] == records
    assert state.completed == completed and state.turn == turn and state.node_failures == {}


def test_other_actions_are_blocked_during_review_and_end_review_stops_midway():
    game_map = generate_map([synthetic_source(24)], difficulty=2, seed=11, config=GameConfig(max_hp=99))
    state = clear(game_map, new_play_state(game_map), "a1-1")
    state = act(game_map, state, type="start_review", node_id="a1-1").state
    for action in (
        {"type": "move", "node_id": "start"},
        {"type": "use_item", "item": "pass"},
        {"type": "exclude_question"},
        {"type": "claim_reward", "option_index": 0},
        {"type": "end_exploration"},
        {"type": "start_review", "node_id": "a1-1"},
    ):
        with pytest.raises(GameRuleError) as err:
            apply_action(game_map, state, action)
        assert err.value.code == "in_review", action
    first = state.review.current()
    state = act(game_map, state, type="answer", choice_index=game_map.questions[first].answer_index).state
    result = act(game_map, state, type="end_review")
    assert result.events == [{"type": "review_ended", "nodeId": "a1-1", "solved": 1, "total": game_map.node("a1-1").monster_count}]
    state = result.state
    assert state.review is None and [e.question_id for e in state.review_log] == [first]
    assert "a1-1" in reachable_nodes(game_map, state)  # 다시 이동할 수 있다


def test_review_is_blocked_during_battle_or_reward():
    game_map = generate_map([synthetic_source(24)], difficulty=2, seed=11, config=GameConfig(max_hp=99))
    state = clear(game_map, new_play_state(game_map), "a1-1")
    in_battle = enter_battle(game_map, state)
    with pytest.raises(GameRuleError) as err:
        act(game_map, in_battle, type="start_review", node_id="a1-1")
    assert err.value.code == "in_battle"
    pending = win(game_map, in_battle)
    assert pending.pending_reward is not None
    with pytest.raises(GameRuleError) as err:
        act(game_map, pending, type="start_review", node_id="a1-1")
    assert err.value.code == "reward_pending"


def test_review_works_after_the_map_has_ended():
    game_map = generate_map([synthetic_source(24)], difficulty=2, seed=11, config=GameConfig(max_hp=99))
    state = clear(game_map, new_play_state(game_map), "a1-1")
    state = act(game_map, state, type="move", node_id="start").state
    state = act(game_map, state, type="end_exploration").state
    result = act(game_map, state, type="start_review", node_id="a1-1")
    assert [e["type"] for e in result.events] == ["review_started"]  # 종료한 지도에서는 이동하지 않는다
    state = result.state
    assert state.current_node_id == "start" and state.status == PlayStatus.ENDED
    while state.review:
        state = act(game_map, state, type="answer", choice_index=game_map.questions[state.review.current()].answer_index).state
    assert state.status == PlayStatus.ENDED and len(state.review_log) == game_map.node("a1-1").monster_count
    with pytest.raises(GameRuleError) as err:
        act(game_map, state, type="move", node_id="a1-1")
    assert err.value.code == "map_ended"


def test_review_skips_excluded_questions():
    game_map, state = battle_map(2)
    node_id = state.battle.node_id
    excluded = state.battle.current().question_id
    state = act(game_map, state, type="exclude_question", reason="오류").state
    state = win(game_map, state)
    state = act(game_map, state, type="claim_reward", option_index=0).state
    state = act(game_map, state, type="start_review", node_id=node_id).state
    assert excluded not in state.review.question_ids and len(state.review.question_ids) == 1

    game_map, state = battle_map(2)
    node_id = state.battle.node_id
    state = act(game_map, state, type="exclude_question").state
    state = act(game_map, state, type="exclude_question").state
    state = act(game_map, state, type="claim_reward", option_index=0).state
    with pytest.raises(GameRuleError) as err:
        act(game_map, state, type="start_review", node_id=node_id)
    assert err.value.code == "no_review_questions"


def test_review_state_survives_save_and_load():
    game_map = generate_map([synthetic_source(24)], difficulty=2, seed=11, config=GameConfig(max_hp=99))
    state = clear(game_map, new_play_state(game_map), "a1-1")
    state = act(game_map, state, type="start_review", node_id="a1-1").state
    state = act(game_map, state, type="answer", choice_index=(game_map.questions[state.review.current()].answer_index + 1) % 4).state
    restored = PlayState.model_validate_json(state.model_dump_json())
    assert restored == state and restored.review.tried == state.review.tried


def test_player_can_choose_which_monster_to_attack():
    """Figma 04-3: 공격할 몬스터를 눌러 바꿀 수 있다. 턴·피해 없이 대상만 바뀌고, 오답 뒤에도 바꿀 수 있다."""
    game_map, state = battle_map(3)
    hp, turn = state.hp, state.turn
    result = act(game_map, state, type="select_target", enemy_slot=2)
    assert result.events == [{"type": "target_selected", "enemySlot": 2, "questionId": state.battle.enemies[2].question_id}]
    state = result.state
    assert state.battle.current().slot == 2 and state.hp == hp and state.turn == turn
    # 오답 후 다른 몬스터로 바꾸고, 다시 돌아오면 고른 오답 기록이 남아 있다
    wrong = current_wrong(game_map, state)
    state = act(game_map, state, type="answer", choice_index=wrong).state
    state = act(game_map, state, type="select_target", enemy_slot=0).state
    assert state.battle.current().slot == 0
    state = act(game_map, state, type="select_target", enemy_slot=2).state
    with pytest.raises(GameRuleError) as err:
        act(game_map, state, type="answer", choice_index=wrong)
    assert err.value.code == "choice_already_tried"
    # 고른 대상을 처치하면 남은 몬스터 중 순번이 빠른 몬스터로 넘어간다
    result = answer(game_map, state)
    assert result.events[-1] == {"type": "next_enemy", "enemySlot": 0, "questionId": state.battle.enemies[0].question_id}
    state = result.state
    with pytest.raises(GameRuleError) as err:
        act(game_map, state, type="select_target", enemy_slot=2)
    assert err.value.code == "invalid_target"
    with pytest.raises(GameRuleError) as err:
        act(game_map, state, type="answer", enemy_slot=1, choice_index=0)
    assert err.value.code == "not_current_enemy"


def test_select_target_requires_battle(small_map, fresh):
    with pytest.raises(GameRuleError) as err:
        act(small_map, fresh, type="select_target", enemy_slot=0)
    assert err.value.code == "not_in_battle"
