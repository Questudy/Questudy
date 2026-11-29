"""밸런스 시뮬레이션 (기능 명세 6절: 전투 체력·소모품·보상 구성 검증용).

가상의 플레이어가 무작위로 만든 지도를 끝까지 플레이한다. 실제 규칙 함수(apply_action)를 그대로
쓰므로 규칙을 바꾸면 결과도 같이 바뀐다.

플레이어 모형
- 문제를 처음 볼 때 확률 knowledge로 정답을 안다. 모르면 아직 고르지 않은 보기 중에서 찍는다.
- 몬스터가 차례로 내는 문제를 푼다. 모르는 문제를 찍다 틀리면 쓰러질 상황이면 회복을 먼저 쓰고,
  회복이 없으면 PASS를 쓴다.
- 보상: HP가 60% 이하이면 회복, 아니면 PASS를 고른다.
- HP 0으로 노드에 실패하면 같은 노드에 다시 도전한다.
결과는 사람이 직접 플레이한 감각을 대신하지 않는다. 수치 후보를 좁히는 데만 쓴다.
"""

from __future__ import annotations

import random
import statistics
from dataclasses import dataclass

from ..questions import Question, QuestionSet
from .config import GameConfig, ItemKind
from .mapgen import generate_map
from .models import GameMap, NodeKind, PlayState, PlayStatus
from .rules import apply_action, new_play_state, reachable_nodes


def synthetic_source(questions: int, *, document_id: str = "sim", pages: int = 30) -> QuestionSet:
    """시뮬레이션·화면 테스트용 가짜 문제 묶음 (문제 questions개). 실제 학습 내용이 없다."""
    items = []
    for i in range(questions):
        items.append(
            Question(
                id=f"{document_id}-{i:03d}",
                document_id=document_id,
                difficulty="중",
                question=f"[샘플] {i + 1}번 문제",
                options=["보기 1", "보기 2", "보기 3", "보기 4"],
                answer_index=(i * 7) % 4,
                explanation="시뮬레이션용 문제입니다.",
                source_page=1 + i * pages // max(1, questions),
                source_excerpt="시뮬레이션용 발췌",
                concept=f"개념 {i + 1}",
            )
        )
    return QuestionSet(document_id=document_id, title="시뮬레이션 자료", questions=items, page_count=pages)


@dataclass
class RunResult:
    completed: bool
    failures: int
    cleared: int
    total: int
    hp: int
    wrong: int
    passes_used: int
    recoveries_used: int


def play(game_map: GameMap, knowledge: float, rng: random.Random) -> RunResult:
    state = new_play_state(game_map)
    knows: dict[str, bool] = {}
    wrong = passes = recoveries = 0
    for _ in range(10_000):
        if not state.active:
            break
        if state.pending_reward:
            options = state.pending_reward.options
            want = ItemKind.RECOVERY if state.hp <= state.max_hp * 0.6 else ItemKind.PASS
            index = next((i for i, o in enumerate(options) if o.item == want), 0)
            state = apply_action(game_map, state, {"type": "claim_reward", "option_index": index}).state
            continue
        if state.battle:
            state, used = _battle_step(game_map, state, knowledge, knows, rng)
            wrong += used == "wrong"
            passes += used == "pass"
            recoveries += used == "recovery"
            continue
        state = _explore_step(game_map, state)
        if state is None:
            break
    final = state if state is not None else new_play_state(game_map)
    cleared = len(set(game_map.battle_ids) & set(final.completed))
    return RunResult(
        completed=final.status == PlayStatus.COMPLETED,
        failures=sum(final.node_failures.values()),
        cleared=cleared,
        total=len(game_map.battle_ids),
        hp=final.hp,
        wrong=wrong,
        passes_used=passes,
        recoveries_used=recoveries,
    )


def _battle_step(game_map: GameMap, state: PlayState, knowledge: float, knows: dict[str, bool], rng: random.Random):
    enemy = state.battle.current()  # 지금 문제를 내는 몬스터
    known = knows.setdefault(enemy.question_id, rng.random() < knowledge)
    question = game_map.questions[enemy.question_id]
    if known:
        return apply_action(game_map, state, {"type": "answer", "choice_index": question.answer_index}).state, "correct"
    danger = state.hp <= enemy.damage  # 이번에 틀리면 HP 0
    if danger and state.inventory.get(ItemKind.RECOVERY, 0) > 0 and state.hp < state.max_hp:
        return apply_action(game_map, state, {"type": "use_item", "item": "recovery"}).state, "recovery"
    if danger and state.inventory.get(ItemKind.PASS, 0) > 0:
        return apply_action(game_map, state, {"type": "use_item", "item": "pass"}).state, "pass"
    tried = set(state.records[enemy.question_id].attempts)
    choice = rng.choice([i for i in range(len(question.options)) if i not in tried])
    result = "correct" if choice == question.answer_index else "wrong"
    return apply_action(game_map, state, {"type": "answer", "choice_index": choice}).state, result


def _explore_step(game_map: GameMap, state: PlayState) -> PlayState | None:
    completed = set(state.completed)
    for node_id in reachable_nodes(game_map, state):
        node = game_map.node(node_id)
        if node_id in completed:
            continue
        if node.kind == NodeKind.BATTLE:
            return apply_action(game_map, state, {"type": "move", "node_id": node_id}).state
    return None


@dataclass
class SimulationSummary:
    knowledge: float
    runs: int
    completion_rate: float
    failure_rate: float
    """노드 실패(HP 0)를 한 번 이상 겪은 플레이 비율."""
    mean_failures: float
    mean_progress: float
    mean_final_hp: float
    mean_wrong: float
    mean_passes: float
    mean_recoveries: float
    mean_battle_nodes: float

    def as_row(self) -> str:
        return (
            f"{self.knowledge:>5.0%} | 완주 {self.completion_rate:>5.1%} | 노드 실패 경험 {self.failure_rate:>5.1%} | "
            f"평균 실패 {self.mean_failures:>4.2f}회 | 완주 시 남은 HP {self.mean_final_hp:>4.1f} | "
            f"오답 {self.mean_wrong:>4.1f} | PASS {self.mean_passes:>3.1f} | 회복 {self.mean_recoveries:>3.1f} | "
            f"전투 노드 {self.mean_battle_nodes:>4.1f}"
        )


def simulate(
    config: GameConfig | None = None,
    *,
    knowledge: float = 0.7,
    runs: int = 300,
    questions: int = 30,
    seed: int = 0,
) -> SimulationSummary:
    config = config or GameConfig()
    rng = random.Random(seed)
    source = synthetic_source(questions)
    results: list[RunResult] = []
    for run in range(runs):
        game_map = generate_map([source], difficulty=2, config=config, seed=seed * 100_003 + run)
        results.append(play(game_map, knowledge, rng))
    finished = [r for r in results if r.completed]
    return SimulationSummary(
        knowledge=knowledge,
        runs=runs,
        completion_rate=sum(r.completed for r in results) / runs,
        failure_rate=sum(r.failures > 0 for r in results) / runs,
        mean_failures=statistics.mean(r.failures for r in results),
        mean_progress=statistics.mean(r.cleared / r.total * 100 for r in results),
        mean_final_hp=statistics.mean(r.hp for r in finished) if finished else 0.0,
        mean_wrong=statistics.mean(r.wrong for r in results),
        mean_passes=statistics.mean(r.passes_used for r in results),
        mean_recoveries=statistics.mean(r.recoveries_used for r in results),
        mean_battle_nodes=statistics.mean(r.total for r in results),
    )
