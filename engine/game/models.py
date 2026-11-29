"""지도(생성 후 변하지 않음)와 플레이 상태(행동마다 갱신)의 데이터 모델.

백엔드는 두 객체를 따로 저장한다.
- GameMap: 지도 생성 시 한 번 저장. 사용자가 고른 난이도(1 하 · 2 중 · 3 상), 문제 은행, 생성 당시 설정을 함께 담는다.
- PlayState: 모든 행동 후 통째로 저장. 판정과 피해 계산은 한 행동 안에서 끝나므로
  저장 단위가 곧 '마지막 완료 턴'이다 (나가기·이어하기).
두 모델 모두 `model_dump(mode="json")` / `model_validate(...)`로 JSON 저장·복원한다.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field, PrivateAttr, model_validator

from ..questions import Question
from .config import GameConfig, ItemKind, RewardOption

MIN_DIFFICULTY = 1
MAX_DIFFICULTY = 3
DIFFICULTY_LABELS = {1: "하", 2: "중", 3: "상"}
"""지도 난이도 (팀 결정: 상·중·하 3단계). 문제 데이터의 difficulty(하·중·상)와 같은 단계다."""
DIFFICULTY_BY_LABEL = {label: level for level, label in DIFFICULTY_LABELS.items()}


def legacy_difficulty(level: int) -> int:
    """예전 지도(version 2 이하)의 1~10 난이도를 3단계로 바꾼다. 1~3 하, 4~7 중, 8~10 상."""
    return 1 if level <= 3 else 2 if level <= 7 else 3


class NodeKind(StrEnum):
    START = "start"
    BATTLE = "battle"


class MapNode(BaseModel):
    id: str
    kind: NodeKind
    area_id: str | None = None
    sequence: int | None = None
    """영역 안 전투 노드 순번 (1부터)."""
    depth: int = 0
    x: float = 0.0
    y: float = 0.0
    title: str = ""
    description: str = ""
    concepts: list[str] = Field(default_factory=list)
    monster_count: int = 0
    enemy_kinds: list[str] = Field(default_factory=list)
    question_ids: list[str] = Field(default_factory=list)
    """몬스터 순서대로 배정한 문제. 몬스터 i가 question_ids[i]를 낸다."""
    pages: tuple[int, int] | None = None


class MapEdge(BaseModel):
    source: str
    target: str
    """source(중앙 쪽) → target(바깥쪽). 진입은 source 중 하나라도 클리어하면 가능하다."""


class MapArea(BaseModel):
    """자료 하나의 영역 (기능 명세 F2). 다른 영역과는 중앙 출발점으로만 이어진다."""

    id: str
    document_id: str
    file_name: str
    document_title: str
    page_count: int
    name: str
    angle: float
    color: str = ""
    dark: str = ""
    light: str = ""
    dx: int = 0
    dy: int = 0
    label: tuple[float, float] = (0.0, 0.0)
    bounds: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    """영역 전체를 감싸는 사각형 (x, y, width, height). 미발견 노드 위치를 알리지 않고 구름을 그릴 때 쓴다."""
    node_ids: list[str] = Field(default_factory=list)
    spare_question_ids: list[str] = Field(default_factory=list)
    """지도에 배치하지 않은 여분 문제. 버리지 않고 questions에 함께 보관한다 (추후 '풀지 않은 문제 풀기' 확장용)."""


class GameMap(BaseModel):
    id: str
    title: str
    seed: int
    version: int = 3
    """3: 난이도 3단계. 2 이하로 저장된 예전 지도는 읽을 때 난이도를 바꾼다."""
    difficulty: int = Field(ge=MIN_DIFFICULTY, le=MAX_DIFFICULTY)
    """지도를 만들 때 사용자가 고른 난이도 (1 하 · 2 중 · 3 상). AI 문제 생성에 쓰이고, 지도에서는 표시만 한다."""
    config: GameConfig
    areas: list[MapArea]
    nodes: list[MapNode]
    edges: list[MapEdge]
    questions: dict[str, Question]

    @model_validator(mode="before")
    @classmethod
    def _upgrade(cls, data):
        if isinstance(data, dict) and data.get("version", 3) < 3 and isinstance(data.get("difficulty"), int):
            data = {**data, "version": 3, "difficulty": legacy_difficulty(data["difficulty"])}
        return data

    _index: dict[str, MapNode] = PrivateAttr(default_factory=dict)
    _parents: dict[str, list[str]] = PrivateAttr(default_factory=dict)
    _children: dict[str, list[str]] = PrivateAttr(default_factory=dict)

    def model_post_init(self, _context, /) -> None:
        self._index = {n.id: n for n in self.nodes}
        self._parents = {n.id: [] for n in self.nodes}
        self._children = {n.id: [] for n in self.nodes}
        for e in self.edges:
            self._children.setdefault(e.source, []).append(e.target)
            self._parents.setdefault(e.target, []).append(e.source)

    @property
    def start_id(self) -> str:
        return next(n.id for n in self.nodes if n.kind == NodeKind.START)

    def node(self, node_id: str) -> MapNode:
        return self._index[node_id]

    def has_node(self, node_id: str) -> bool:
        return node_id in self._index

    def parents(self, node_id: str) -> list[str]:
        return self._parents.get(node_id, [])

    def children(self, node_id: str) -> list[str]:
        return self._children.get(node_id, [])

    def neighbors(self, node_id: str) -> list[str]:
        return self.parents(node_id) + self.children(node_id)

    @property
    def battle_ids(self) -> list[str]:
        return [n.id for n in self.nodes if n.kind == NodeKind.BATTLE]

    def area(self, area_id: str) -> MapArea:
        return next(a for a in self.areas if a.id == area_id)


class EnemyStatus(StrEnum):
    ALIVE = "alive"
    DEFEATED = "defeated"
    PASSED = "passed"
    EXCLUDED = "excluded"


class Enemy(BaseModel):
    slot: int
    question_id: str
    kind: str
    damage: int
    status: EnemyStatus = EnemyStatus.ALIVE


class Battle(BaseModel):
    node_id: str
    enemies: list[Enemy]
    turn: int = 0
    entered_from: str = ""
    """전투 노드에 들어오기 직전 위치. HP 0으로 실패하면 이곳으로 돌아간다."""
    attempt: int = 1
    """이 노드에 몇 번째 도전하는지 (실패 후 재도전이면 2 이상)."""
    target_slot: int | None = None
    """플레이어가 고른 공격 대상 (select_target). 없거나 이미 쓰러졌으면 순번이 가장 빠른 몬스터."""

    def alive(self) -> list[Enemy]:
        return [e for e in self.enemies if e.status == EnemyStatus.ALIVE]

    def current(self) -> Enemy | None:
        """지금 문제를 내는 몬스터: 플레이어가 고른 대상, 고르지 않았으면 살아 있는 몬스터 중 순번이 가장 빠른 한 마리."""
        alive = self.alive()
        chosen = next((e for e in alive if e.slot == self.target_slot), None)
        return chosen or (alive[0] if alive else None)

    def enemy(self, slot: int) -> Enemy | None:
        return next((e for e in self.enemies if e.slot == slot), None)


class Review(BaseModel):
    """복기: 클리어한 노드의 문제를 처음부터 다시 푼다. HP·아이템·진행 기록에 영향이 없다."""

    node_id: str
    question_ids: list[str]
    index: int = 0
    """지금 풀고 있는 문제의 위치."""
    tried: list[int] = Field(default_factory=list)
    """지금 문제에서 이번 복기 중에 고른 오답."""
    solved: list[str] = Field(default_factory=list)

    def current(self) -> str | None:
        return self.question_ids[self.index] if self.index < len(self.question_ids) else None


class ReviewEntry(BaseModel):
    """복기에서 문제 하나를 풀어낸 기록. 오답 노트에 함께 쓴다."""

    node_id: str
    question_id: str
    attempts: list[int]
    """고른 보기 순서 (마지막이 정답)."""

    @property
    def first_try(self) -> bool:
        return len(self.attempts) == 1


class QuestionOutcome(StrEnum):
    """문제별 결과 구분."""

    FIRST_TRY = "first_try_correct"
    RETRY = "retry_correct"
    PASSED = "passed"
    EXCLUDED = "excluded"
    UNRESOLVED = "unresolved"


class QuestionRecord(BaseModel):
    question_id: str
    node_id: str
    attempts: list[int] = Field(default_factory=list)
    """전투에서 제출한 보기 번호를 순서대로 (오답 이력 포함)."""
    outcome: QuestionOutcome = QuestionOutcome.UNRESOLVED
    exclude_reason: str | None = None

    @property
    def resolved(self) -> bool:
        return self.outcome != QuestionOutcome.UNRESOLVED


class RewardOffer(BaseModel):
    node_id: str
    options: list[RewardOption]


class PlayStatus(StrEnum):
    ACTIVE = "active"
    COMPLETED = "completed"
    """전체 전투 노드 클리어 (진행률 100%)."""
    ENDED = "ended"
    """사용자가 '탐험 종료'를 선택 (아카이빙)."""


class PlayState(BaseModel):
    map_id: str
    status: PlayStatus = PlayStatus.ACTIVE
    hp: int
    max_hp: int
    inventory: dict[ItemKind, int] = Field(default_factory=dict)
    current_node_id: str
    discovered: list[str] = Field(default_factory=list)
    completed: list[str] = Field(default_factory=list)
    """통과 가능한 노드: 출발점과 클리어한 전투 노드."""
    node_failures: dict[str, int] = Field(default_factory=dict)
    """노드별 실패(HP 0) 횟수. 실패해도 지도는 계속되고, 그 노드는 미클리어로 남는다."""
    battle: Battle | None = None
    pending_reward: RewardOffer | None = None
    review: Review | None = None
    review_log: list[ReviewEntry] = Field(default_factory=list)
    records: dict[str, QuestionRecord] = Field(default_factory=dict)
    turn: int = 0
    """전체 답안 제출 횟수 (전투)."""
    revision: int = 0
    """성공한 행동마다 1 증가. 백엔드는 저장 충돌 확인에 쓸 수 있다."""

    @property
    def active(self) -> bool:
        return self.status == PlayStatus.ACTIVE
