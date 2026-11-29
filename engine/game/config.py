"""게임 설정.

기능 명세 기준으로 값을 세 부류로 나눈다. 수치를 바꿀 때 어느 부류인지 먼저 확인한다.
- 확정 규칙: 명세에서 확정된 값. 바꾸려면 팀 합의가 필요하다.
- 임시값(6절): 샘플 자료와 실제 플레이로 조정할 값. `python -m engine simulate`로 비교한다.
- 재논의 항목(5절): 현재 기준을 기본값으로 두고, 대안을 설정으로 켤 수 있게 했다.

지도는 생성 시점의 설정을 함께 저장한다. 나중에 기본값이 바뀌어도 진행 중인 지도의 규칙은 바뀌지 않는다.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ItemKind(StrEnum):
    RECOVERY = "recovery"
    """회복 소모품. 프론트 목업의 inventory.recovery와 같은 이름."""
    PASS = "pass"


class RewardOption(BaseModel):
    model_config = ConfigDict(frozen=True)

    item: ItemKind
    quantity: int = Field(default=1, ge=1)
    weight: float = Field(default=1.0, gt=0)
    """보상 후보로 뽑힐 상대 가중치."""


class GameConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    # ---- 확정 규칙 (기능 명세 F4, 6절) --------------------------------------
    min_enemies_per_node: int = 2
    max_enemies_per_node: int = 3
    """노드당 몬스터 수 (팀 결정 2026-11-29: 2~3마리)."""

    # ---- 임시값 (기능 명세 6절: 샘플 자료·플레이로 조정) ---------------------
    max_hp: int = 5
    """하트 5개. 반격 제외(2026-11-29) 후 시뮬레이션으로 다시 맞춘 값."""
    start_hp: int | None = None
    """None이면 max_hp로 시작."""
    wrong_answer_damage: int = 1
    """오답 한 번에 줄어드는 HP (팀 결정: 1)."""
    recovery_amount: int = 2
    start_inventory: dict[ItemKind, int] = Field(default_factory=lambda: {ItemKind.RECOVERY: 1, ItemKind.PASS: 1})
    reward_choice_count: int = 2
    reward_pool: tuple[RewardOption, ...] = (
        RewardOption(item=ItemKind.RECOVERY, quantity=1, weight=4),
        RewardOption(item=ItemKind.PASS, quantity=1, weight=3),
        RewardOption(item=ItemKind.RECOVERY, quantity=2, weight=1),
        RewardOption(item=ItemKind.PASS, quantity=2, weight=1),
    )
    """보상 후보. 서로 다른 후보 reward_choice_count개를 가중치로 뽑는다. 회복이 매번 나오지는 않는다(F4)."""

    min_battle_nodes_per_area: int = 1
    """자료 하나로 만들 수 있는 최소 전투 노드 수. 첫 구현(전투 노드 하나)을 위해 1."""
    max_battle_nodes_per_area: int = 12
    max_battle_nodes_total: int = 40
    target_enemies_per_node: float = 2.5
    """노드당 평균 몬스터 수 목표 (2~3 사이)."""
    max_layer_width: int = 3
    """같은 깊이에 나란히 놓이는 전투 노드 최대 수 (분기 폭)."""
    hp_after_failure: int | None = None
    """HP가 0이 되어 노드에 실패한 뒤 회복되는 HP. None이면 최대 HP까지 회복한다."""

    # ---- 재논의 항목 (기능 명세 5절) ----------------------------------------
    clear_recovery: int = 0
    """노드 클리어 시 자동 회복량. 현재 기준은 0 (자동 회복 없음)."""

    # ---- 화면 배치 (프론트 목업 world 크기와 같음) -----------------------------
    world_width: int = 2400
    world_height: int = 1800

    @model_validator(mode="after")
    def _check(self) -> GameConfig:
        if not 1 <= self.min_enemies_per_node <= self.max_enemies_per_node:
            raise ValueError("몬스터 수 범위가 올바르지 않습니다.")
        if self.max_hp < 1 or (self.start_hp is not None and not 1 <= self.start_hp <= self.max_hp):
            raise ValueError("HP 설정이 올바르지 않습니다.")
        if not self.reward_pool or self.reward_choice_count < 1:
            raise ValueError("보상 설정이 올바르지 않습니다.")
        if self.hp_after_failure is not None and not 1 <= self.hp_after_failure <= self.max_hp:
            raise ValueError("실패 후 회복 HP는 1 이상 최대 HP 이하여야 합니다.")
        if self.max_layer_width < 1 or self.min_battle_nodes_per_area < 1:
            raise ValueError("지도 크기 설정이 올바르지 않습니다.")
        return self

    @property
    def initial_hp(self) -> int:
        return self.start_hp if self.start_hp is not None else self.max_hp
