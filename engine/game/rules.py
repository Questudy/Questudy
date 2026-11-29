"""게임 규칙 판정 (QS-18 전투, QS-13 노드 개방·이동·진행도, QS-14 보상·회복·PASS, 종료, 복기).

`apply_action(지도, 상태, 행동)`은 입력 상태를 바꾸지 않고 새 상태와 이벤트 목록을 돌려준다.
규칙 위반은 상태를 바꾸지 않고 `GameRuleError(code, message)`를 낸다. 판정은 모두 여기서 하고
화면은 돌려받은 상태·이벤트를 표시만 한다 (CONTRIBUTING: 정답 판정·피해 계산·입장 허용·진행도는 백엔드 결정).

적용한 규칙
- 난이도: 지도를 만들 때 사용자가 1~10 중에서 고른다. 지도 안에는 난이도 선택 노드가 없다. (팀 결정 2026-11-29)
- 이동: 발견한 노드 중, 클리어한 노드를 거쳐 갈 수 있는 노드만. 미클리어 전투 노드는 앞 노드(부모) 중
  하나라도 클리어해야 들어간다 (합류 지점 포함). 클리어한 노드는 재전투 없이 통과한다. (기능 명세 F5)
- 전투 (팀 결정 2026-11-29): 노드당 몬스터 2~3마리가 한 마리씩 차례로 문제를 낸다.
    지금 몬스터의 문제 출제 → 정답이면 그 몬스터 처치 → 다음 몬스터 문제 출제 → … → 모두 처치하면 승리
    Figma 최종 시안(04-3)에 맞춰 플레이어가 살아 있는 몬스터 중 공격 대상을 바꿀 수 있다 (select_target,
    오답 뒤에도 가능, 턴·피해 없음). 고르지 않으면 순번 순서대로 나온다. (팀 확인 필요)
    오답이면 플레이어 HP -1 (wrong_answer_damage), 같은 몬스터의 같은 문제에 다시 답한다. 반격은 없다.
- 아이템 사용과 문제 오류 제외는 턴을 쓰지 않고 피해도 없다. PASS·오류 제외는 지금 몬스터에 적용되어
  다음 몬스터로 넘어가며, 정답과 따로 기록한다.
- HP 0 (팀 결정 2026-11-29): 그 노드만 실패한다. 노드는 미클리어로 남고 실패 횟수를 기록하며, 들어오기 전
  위치로 돌아가고 HP를 회복한다(hp_after_failure). 지도는 계속된다.
- 승리: 클리어·인접 노드 공개·보상 제시. 전체 전투 노드 클리어(진행률 100%) 또는 '탐험 종료'로 결과를 확정한다.
- 복기 (팀 결정 2026-11-29): 클리어한 노드에 다시 들어가 그 노드의 문제를 처음부터 차례로 다시 푼다.
  종료한 지도에서도 할 수 있다. 오답 노트는 view.build_wrong_note()로 클리어한 노드에서 본다.

명세에 없어 이 구현에서 정한 사항 (팀 확인 필요, README의 '구현에서 정한 사항' 참고)
- 이미 틀린 보기를 다시 제출하면 턴을 쓰지 않고 거절한다 (choice_already_tried).
- 회복 아이템은 전투 중과 지도 이동 중 모두 쓸 수 있다. PASS는 전투 중에만 쓸 수 있다.
- 전투 중에는 다른 노드로 이동할 수 없다 (후퇴 없음). 나가기는 저장만 하므로 이어 하면 같은 전투로 돌아온다.
- 보상이 제시되면 하나를 고르기 전까지 이동·아이템 사용을 막는다. 보상 후보는 지도 시드로 정해져
  나갔다 들어와도 바뀌지 않는다.
- 문제 오류 제외와 PASS 직후에도 정답·해설·근거를 공개한다.
- 마지막 전투 노드를 클리어하면 보상 없이 지도 완료로 끝난다.
- 실패한 노드에 다시 들어가면 아직 풀지 못한 문제의 몬스터만 나온다. 이미 맞히거나 PASS·제외한 문제는
  결과가 확정되어 다시 나오지 않고, 이미 고른 오답 기록도 유지된다.
- 복기는 연습이다: HP가 줄지 않고 아이템·보상이 없으며, 지도 진행과 문제별 결과(첫 도전 기록)를 바꾸지 않는다.
  복기에서 푼 기록은 review_log에 따로 남아 오답 노트에 함께 보인다. 오류로 제외한 문제는 복기에서 뺀다.
  복기 중에는 다른 행동을 막고, '그만하기'(end_review)로 언제든 나올 수 있다.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from ..questions import Question
from .actions import (
    Action,
    AnswerAction,
    ClaimRewardAction,
    EndExplorationAction,
    EndReviewAction,
    ExcludeQuestionAction,
    MoveAction,
    SelectTargetAction,
    StartReviewAction,
    UseItemAction,
    parse_action,
)
from .config import ItemKind, RewardOption
from .models import (
    Battle,
    Enemy,
    EnemyStatus,
    GameMap,
    MapNode,
    NodeKind,
    PlayState,
    PlayStatus,
    QuestionOutcome,
    QuestionRecord,
    Review,
    ReviewEntry,
    RewardOffer,
)


class GameRuleError(Exception):
    """규칙상 허용되지 않는 행동. 상태는 바뀌지 않는다. FastAPI에서는 409 등으로 돌려주면 된다."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


@dataclass
class ActionResult:
    state: PlayState
    events: list[dict] = field(default_factory=list)


def new_play_state(game_map: GameMap) -> PlayState:
    """지도에 처음 입장할 때의 상태."""
    config = game_map.config
    start = game_map.start_id
    inventory = {kind: 0 for kind in ItemKind}
    inventory.update(config.start_inventory)
    return PlayState(
        map_id=game_map.id,
        hp=config.initial_hp,
        max_hp=config.max_hp,
        inventory=inventory,
        current_node_id=start,
        discovered=[start, *game_map.children(start)],
        completed=[start],
    )


def apply_action(game_map: GameMap, state: PlayState, action: Action | dict) -> ActionResult:
    action = parse_action(action)
    if state.map_id != game_map.id:
        raise GameRuleError("map_mismatch", "다른 지도의 진행 상태예요.")
    turn = _Turn(game_map, state.model_copy(deep=True))
    handler = {
        MoveAction: turn.move,
        SelectTargetAction: turn.select_target,
        AnswerAction: turn.answer,
        UseItemAction: turn.use_item,
        ExcludeQuestionAction: turn.exclude_question,
        ClaimRewardAction: turn.claim_reward,
        StartReviewAction: turn.start_review,
        EndReviewAction: turn.end_review,
        EndExplorationAction: turn.end_exploration,
    }[type(action)]
    handler(action)
    turn.state.revision += 1
    return ActionResult(turn.state, turn.events)


def reachable_nodes(game_map: GameMap, state: PlayState) -> list[str]:
    """지금 이동할 수 있는 노드 (현재 노드 포함). 전투·보상 선택·복기 중이거나 종료되면 빈 목록.

    현재 위치에서 통과 가능한 노드(state.completed)만 거쳐 닿는 노드이며, 미통과 노드는 부모 중 하나가
    통과 가능해야 들어갈 수 있다. 미통과 노드는 들어갈 수만 있고 거쳐 지나갈 수는 없다.
    """
    if not state.active or state.battle or state.pending_reward or state.review:
        return []
    completed = set(state.completed)
    discovered = set(state.discovered)
    current = state.current_node_id
    result = {current}
    queue = [current]
    while queue:
        node_id = queue.pop()
        for neighbor in game_map.neighbors(node_id):
            if neighbor in result or neighbor not in discovered:
                continue
            if neighbor in completed:
                result.add(neighbor)
                queue.append(neighbor)
            elif any(nb in completed for nb in game_map.neighbors(neighbor)):
                result.add(neighbor)
    order = {n.id: i for i, n in enumerate(game_map.nodes)}
    return sorted(result, key=order.__getitem__)


def progress(game_map: GameMap, state: PlayState) -> dict[str, float | int]:
    """학습 진행도 (F6): 클리어한 전투 노드 / 전체 전투 노드 × 100. 미발견 노드도 분모에 포함."""
    battles = game_map.battle_ids
    done = len(set(battles) & set(state.completed))
    total = len(battles)
    return {"completed": done, "total": total, "percent": round(done / total * 100, 1) if total else 0.0}


def reveal(question: Question) -> dict[str, object]:
    """문제를 맞히거나 PASS·오류 제외한 뒤 공개하는 정보."""
    return {
        "answerIndex": question.answer_index,
        "explanation": question.explanation,
        "sourcePage": question.source_page,
        "sourceExcerpt": question.source_excerpt,
    }


def roll_reward(game_map: GameMap, node_id: str) -> RewardOffer:
    """보상 후보. 지도 시드와 노드로 정해지므로 다시 계산해도 같다."""
    config = game_map.config
    rng = random.Random(f"{game_map.seed}:{node_id}:reward")
    pool = list(config.reward_pool)
    options: list[RewardOption] = []
    while pool and len(options) < config.reward_choice_count:
        pick = rng.choices(range(len(pool)), [o.weight for o in pool])[0]
        options.append(pool.pop(pick))
    return RewardOffer(node_id=node_id, options=options)


class _Turn:
    def __init__(self, game_map: GameMap, state: PlayState) -> None:
        self.map = game_map
        self.state = state
        self.config = game_map.config
        self.events: list[dict] = []

    def emit(self, type_: str, **data: object) -> None:
        self.events.append({"type": type_, **data})

    # ------------------------------------------------------------ 공통 검사
    def require_active(self) -> None:
        if not self.state.active:
            raise GameRuleError("map_ended", "이미 종료된 지도예요. 클리어한 노드의 복기와 오답 노트만 볼 수 있어요.")

    def require_not_reviewing(self) -> None:
        if self.state.review:
            raise GameRuleError("in_review", "복기 중이에요. 복기를 마치거나 그만한 뒤에 해 주세요.")

    def require_exploring(self) -> None:
        self.require_not_reviewing()
        self.require_active()
        if self.state.battle:
            raise GameRuleError("in_battle", "전투 중에는 이동할 수 없어요.")
        if self.state.pending_reward:
            raise GameRuleError("reward_pending", "먼저 보상을 선택해 주세요.")

    def require_battle(self) -> Battle:
        self.require_not_reviewing()
        self.require_active()
        if not self.state.battle:
            raise GameRuleError("not_in_battle", "전투 중이 아니에요.")
        if self.state.pending_reward:
            raise GameRuleError("reward_pending", "먼저 보상을 선택해 주세요.")
        return self.state.battle

    def current_enemy(self, battle: Battle, slot: int | None) -> Enemy:
        """지금 문제를 내는 몬스터. slot을 주면 그 몬스터가 지금 차례인지 확인한다."""
        enemy = battle.current()
        if enemy is None:  # 정상 흐름에서는 생기지 않는다 (모두 처치되면 전투가 끝난다)
            raise GameRuleError("no_enemy", "남은 몬스터가 없어요.")
        if slot is not None and slot != enemy.slot:
            raise GameRuleError("not_current_enemy", f"지금은 몬스터 {enemy.slot + 1}의 문제를 풀 차례예요.")
        return enemy

    def next_or_victory(self, battle: Battle) -> None:
        """지금 몬스터가 빠진 뒤: 다음 몬스터가 문제를 내거나, 남은 몬스터가 없으면 승리."""
        battle.target_slot = None
        nxt = battle.current()
        if nxt is None:
            self.victory(battle)
        else:
            self.emit("next_enemy", enemySlot=nxt.slot, questionId=nxt.question_id)

    def node(self, node_id: str) -> MapNode:
        if not self.map.has_node(node_id):
            raise GameRuleError("unknown_node", "존재하지 않는 노드예요.")
        return self.map.node(node_id)

    def go_to(self, node: MapNode) -> None:
        if node.id not in self.state.discovered:
            raise GameRuleError("node_hidden", "아직 발견하지 않은 노드예요.")
        if node.id not in reachable_nodes(self.map, self.state):
            raise GameRuleError("not_reachable", "먼저 연결된 앞 노드를 클리어해 주세요.")
        if node.id != self.state.current_node_id:
            self.state.current_node_id = node.id
            self.emit("moved", nodeId=node.id)

    def reveal_children(self, node_id: str) -> None:
        new = [c for c in self.map.neighbors(node_id) if c not in self.state.discovered]
        self.state.discovered.extend(new)
        if new:
            self.emit("nodes_revealed", nodeIds=new)

    # ------------------------------------------------------------ 이동
    def move(self, action: MoveAction) -> None:
        self.require_exploring()
        node = self.node(action.node_id)
        came_from = self.state.current_node_id
        self.go_to(node)
        if node.id not in self.state.completed and node.kind == NodeKind.BATTLE:
            self.start_battle(node, came_from)

    # ------------------------------------------------------------ 전투
    def start_battle(self, node: MapNode, came_from: str) -> None:
        enemies = []
        for i, qid in enumerate(node.question_ids):
            record = self.state.records.setdefault(qid, QuestionRecord(question_id=qid, node_id=node.id))
            if record.resolved:  # 실패 전에 이미 해결한 문제는 다시 나오지 않는다
                continue
            enemies.append(Enemy(slot=i, question_id=qid, kind=node.enemy_kinds[i], damage=self.config.wrong_answer_damage))
        attempt = self.state.node_failures.get(node.id, 0) + 1
        battle = Battle(node_id=node.id, enemies=enemies, entered_from=came_from, attempt=attempt)
        self.state.battle = battle
        self.emit(
            "battle_started", nodeId=node.id, enemySlots=[e.slot for e in enemies],
            currentSlot=enemies[0].slot if enemies else None, attempt=attempt,
        )
        if not enemies:  # 남은 문제가 없으면 (정상 흐름에서는 생기지 않음) 바로 클리어
            self.victory(battle)

    def select_target(self, action: SelectTargetAction) -> None:
        """공격 대상(문제를 풀 몬스터) 바꾸기. 턴을 쓰지 않고 피해도 없다. 고른 오답 기록은 문제별로 남는다."""
        battle = self.require_battle()
        enemy = battle.enemy(action.enemy_slot)
        if enemy is None or enemy.status != EnemyStatus.ALIVE:
            raise GameRuleError("invalid_target", "이미 쓰러졌거나 없는 몬스터예요.")
        if battle.current() is enemy:
            return
        battle.target_slot = enemy.slot
        self.emit("target_selected", enemySlot=enemy.slot, questionId=enemy.question_id)

    def answer(self, action: AnswerAction) -> None:
        if self.state.review:
            self.review_answer(action)
            return
        battle = self.require_battle()
        enemy = self.current_enemy(battle, action.enemy_slot)
        question = self.map.questions[enemy.question_id]
        if not 0 <= action.choice_index < len(question.options):
            raise GameRuleError("invalid_choice", "없는 보기예요.")
        record = self.state.records[enemy.question_id]
        if action.choice_index in record.attempts:
            raise GameRuleError("choice_already_tried", "이미 골랐던 오답이에요. 다른 보기를 골라 주세요.")

        record.attempts.append(action.choice_index)
        self.state.turn += 1
        battle.turn += 1
        if action.choice_index == question.answer_index:
            enemy.status = EnemyStatus.DEFEATED
            record.outcome = QuestionOutcome.FIRST_TRY if len(record.attempts) == 1 else QuestionOutcome.RETRY
            self.emit(
                "answer_judged", enemySlot=enemy.slot, questionId=question.id, choiceIndex=action.choice_index,
                correct=True, outcome=record.outcome.value, reveal=reveal(question),
            )
            self.emit("enemy_defeated", enemySlot=enemy.slot)
            self.next_or_victory(battle)
            return

        # 오답: 플레이어 HP 감소, 같은 몬스터가 같은 문제를 다시 낸다
        self.emit("answer_judged", enemySlot=enemy.slot, questionId=question.id, choiceIndex=action.choice_index, correct=False)
        self.state.hp = max(0, self.state.hp - enemy.damage)
        self.emit("player_damaged", amount=enemy.damage, hp=self.state.hp, enemySlot=enemy.slot)
        if self.state.hp <= 0:
            self.fail_node(battle)

    def fail_node(self, battle: Battle) -> None:
        """HP 0: 그 노드만 실패. 들어오기 전 위치로 돌아가고 HP를 회복한다. 지도는 계속된다."""
        node_id = battle.node_id
        failures = self.state.node_failures.get(node_id, 0) + 1
        self.state.node_failures[node_id] = failures
        self.state.battle = None
        self.state.current_node_id = battle.entered_from or self.map.parents(node_id)[0]
        self.state.hp = self.config.hp_after_failure or self.state.max_hp
        self.emit(
            "battle_lost", nodeId=node_id, failures=failures, returnedTo=self.state.current_node_id, hp=self.state.hp,
        )

    def victory(self, battle: Battle) -> None:
        node_id = battle.node_id
        self.state.battle = None
        self.state.completed.append(node_id)
        self.emit("battle_won", nodeId=node_id)
        self.reveal_children(node_id)
        if self.config.clear_recovery > 0 and self.state.hp < self.state.max_hp:
            healed = min(self.state.max_hp, self.state.hp + self.config.clear_recovery) - self.state.hp
            self.state.hp += healed
            self.emit("hp_recovered", amount=healed, hp=self.state.hp, source="clear")
        if set(self.map.battle_ids) <= set(self.state.completed):
            self.state.status = PlayStatus.COMPLETED
            self.emit("map_completed")
            self.emit("map_ended", reason="completed")
            return
        offer = roll_reward(self.map, node_id)
        self.state.pending_reward = offer
        self.emit("reward_offered", nodeId=node_id, options=[{"index": i, "item": o.item.value, "quantity": o.quantity} for i, o in enumerate(offer.options)])

    # ------------------------------------------------------------ 아이템·제외
    def use_item(self, action: UseItemAction) -> None:
        self.require_not_reviewing()
        self.require_active()
        if self.state.pending_reward:
            raise GameRuleError("reward_pending", "먼저 보상을 선택해 주세요.")
        if self.state.inventory.get(action.item, 0) <= 0:
            raise GameRuleError("no_item", "남은 아이템이 없어요.")
        if action.item == ItemKind.RECOVERY:
            if self.state.hp >= self.state.max_hp:
                raise GameRuleError("hp_full", "HP가 이미 가득 찼어요.")
            healed = min(self.state.max_hp, self.state.hp + self.config.recovery_amount) - self.state.hp
            self.state.hp += healed
            self.state.inventory[action.item] -= 1
            self.emit("item_used", item=action.item.value, healed=healed, hp=self.state.hp, remaining=self.state.inventory[action.item])
            return

        battle = self.require_battle()
        enemy = self.current_enemy(battle, action.enemy_slot)
        question = self.map.questions[enemy.question_id]
        enemy.status = EnemyStatus.PASSED
        self.state.records[enemy.question_id].outcome = QuestionOutcome.PASSED
        self.state.inventory[action.item] -= 1
        self.emit(
            "item_used", item=action.item.value, enemySlot=enemy.slot, questionId=question.id,
            remaining=self.state.inventory[action.item], reveal=reveal(question),
        )
        self.next_or_victory(battle)

    def exclude_question(self, action: ExcludeQuestionAction) -> None:
        battle = self.require_battle()
        enemy = self.current_enemy(battle, action.enemy_slot)
        question = self.map.questions[enemy.question_id]
        enemy.status = EnemyStatus.EXCLUDED
        record = self.state.records[enemy.question_id]
        record.outcome = QuestionOutcome.EXCLUDED
        record.exclude_reason = action.reason.strip() or None
        self.emit("question_excluded", enemySlot=enemy.slot, questionId=question.id, reveal=reveal(question))
        self.next_or_victory(battle)

    # ------------------------------------------------------------ 복기
    def start_review(self, action: StartReviewAction) -> None:
        self.require_not_reviewing()
        node = self.node(action.node_id)
        if node.kind != NodeKind.BATTLE or node.id not in self.state.completed:
            raise GameRuleError("not_cleared", "클리어한 전투 노드만 복기할 수 있어요.")
        if self.state.active:
            if self.state.battle:
                raise GameRuleError("in_battle", "전투 중에는 복기할 수 없어요.")
            if self.state.pending_reward:
                raise GameRuleError("reward_pending", "먼저 보상을 선택해 주세요.")
            self.go_to(node)  # 진행 중인 지도에서는 그 노드로 이동해서 복기한다
        questions = [
            qid for qid in node.question_ids
            if (rec := self.state.records.get(qid)) is None or rec.outcome != QuestionOutcome.EXCLUDED
        ]
        if not questions:
            raise GameRuleError("no_review_questions", "이 노드에는 다시 풀 문제가 없어요 (모두 오류로 제외됨).")
        self.state.review = Review(node_id=node.id, question_ids=questions)
        self.emit("review_started", nodeId=node.id, total=len(questions), questionId=questions[0])

    def review_answer(self, action: AnswerAction) -> None:
        review = self.state.review
        qid = review.current()
        question = self.map.questions[qid]
        if not 0 <= action.choice_index < len(question.options):
            raise GameRuleError("invalid_choice", "없는 보기예요.")
        if action.choice_index in review.tried:
            raise GameRuleError("choice_already_tried", "이미 골랐던 오답이에요. 다른 보기를 골라 주세요.")
        if action.choice_index != question.answer_index:
            review.tried.append(action.choice_index)
            self.emit("review_answer", questionId=qid, choiceIndex=action.choice_index, correct=False)
            return
        attempts = [*review.tried, action.choice_index]
        self.state.review_log.append(ReviewEntry(node_id=review.node_id, question_id=qid, attempts=attempts))
        review.solved.append(qid)
        review.tried = []
        review.index += 1
        self.emit(
            "review_answer", questionId=qid, choiceIndex=action.choice_index, correct=True,
            firstTry=len(attempts) == 1, reveal=reveal(question),
        )
        nxt = review.current()
        if nxt is not None:
            self.emit("review_next", questionId=nxt, index=review.index)
            return
        entries = self.state.review_log[-len(review.solved):]
        self.emit(
            "review_completed", nodeId=review.node_id, total=len(review.question_ids),
            firstTry=sum(1 for e in entries if e.first_try),
        )
        self.state.review = None

    def end_review(self, action: EndReviewAction) -> None:
        review = self.state.review
        if review is None:
            raise GameRuleError("not_in_review", "복기 중이 아니에요.")
        self.emit("review_ended", nodeId=review.node_id, solved=len(review.solved), total=len(review.question_ids))
        self.state.review = None

    # ------------------------------------------------------------ 보상·종료
    def claim_reward(self, action: ClaimRewardAction) -> None:
        self.require_not_reviewing()
        self.require_active()
        offer = self.state.pending_reward
        if offer is None:
            raise GameRuleError("no_reward", "받을 보상이 없어요.")
        if not 0 <= action.option_index < len(offer.options):
            raise GameRuleError("invalid_reward", "없는 보상이에요.")
        option = offer.options[action.option_index]
        self.state.inventory[option.item] = self.state.inventory.get(option.item, 0) + option.quantity
        self.state.pending_reward = None
        self.emit("reward_claimed", item=option.item.value, quantity=option.quantity, total=self.state.inventory[option.item])

    def end_exploration(self, action: EndExplorationAction) -> None:
        self.require_not_reviewing()
        self.require_active()
        self.state.status = PlayStatus.ENDED
        self.state.battle = None
        self.state.pending_reward = None
        self.emit("map_ended", reason="user_ended")
