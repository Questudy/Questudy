"""플레이어 행동. 프론트 요청 본문을 그대로 `parse_action()`에 넘길 수 있다.

    {"type": "move", "node_id": "a1-2"}
    {"type": "select_target", "enemy_slot": 1}       # 전투: 공격할(문제를 풀) 몬스터 고르기. 턴을 쓰지 않는다
    {"type": "answer", "choice_index": 2}            # 전투: 지금 몬스터의 문제 / 복기: 지금 문제
    {"type": "use_item", "item": "recovery"}
    {"type": "use_item", "item": "pass"}             # 지금 몬스터의 문제를 넘긴다
    {"type": "exclude_question", "reason": "보기 2와 3이 모두 맞습니다"}
    {"type": "claim_reward", "option_index": 0}
    {"type": "start_review", "node_id": "a1-2"}      # 클리어한 노드 복기 시작
    {"type": "end_review"}                           # 복기 그만하기
    {"type": "end_exploration"}

enemy_slot은 생략한다. 넣으면 지금 차례인 몬스터와 같은지 확인한다 (오래된 화면에서 보낸 요청 방지).
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from .config import ItemKind


class _Action(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class MoveAction(_Action):
    type: Literal["move"] = "move"
    node_id: str


class SelectTargetAction(_Action):
    type: Literal["select_target"] = "select_target"
    enemy_slot: int


class AnswerAction(_Action):
    type: Literal["answer"] = "answer"
    choice_index: int
    enemy_slot: int | None = None


class UseItemAction(_Action):
    type: Literal["use_item"] = "use_item"
    item: ItemKind
    enemy_slot: int | None = None
    """생략 가능. 넣으면 PASS할 몬스터가 지금 차례인지 확인한다. 회복에는 쓰지 않는다."""


class ExcludeQuestionAction(_Action):
    type: Literal["exclude_question"] = "exclude_question"
    enemy_slot: int | None = None
    reason: str = Field(default="", max_length=500)


class ClaimRewardAction(_Action):
    type: Literal["claim_reward"] = "claim_reward"
    option_index: int


class StartReviewAction(_Action):
    type: Literal["start_review"] = "start_review"
    node_id: str


class EndReviewAction(_Action):
    type: Literal["end_review"] = "end_review"


class EndExplorationAction(_Action):
    type: Literal["end_exploration"] = "end_exploration"


Action = Annotated[
    MoveAction | SelectTargetAction | AnswerAction | UseItemAction | ExcludeQuestionAction | ClaimRewardAction | StartReviewAction | EndReviewAction | EndExplorationAction,
    Field(discriminator="type"),
]

_adapter: TypeAdapter[Action] = TypeAdapter(Action)


def parse_action(data: dict | Action) -> Action:
    """dict(JSON)를 행동 객체로 바꾼다. 잘못된 값은 pydantic ValidationError(→ FastAPI 422)."""
    if isinstance(data, BaseModel):
        return data  # type: ignore[return-value]
    return _adapter.validate_python(data)
