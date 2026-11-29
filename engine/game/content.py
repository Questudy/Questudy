"""게임 콘텐츠 데이터 (수행계획서 3.3: 적 유형·아이템·보상 항목은 팀 자체 정의 데이터).

`kind`는 화면이 이미지·애니메이션을 고르는 키다. 이름은 화면에서 바꿔 써도 된다.
오답 한 번의 피해는 GameConfig.wrong_answer_damage로 모든 몬스터가 같다 (몬스터별 피해량은 미정).
"""

from __future__ import annotations

# Figma 최종 시안(04-3 전투)의 몬스터 세 종류. 화면은 kind로 그림(frontend/public/assets/monster-*.png)을 고른다.
ENEMY_KINDS: tuple[tuple[str, str], ...] = (
    ("book", "책 괴물"),
    ("pencil", "연필 벌레"),
    ("bat", "종이 박쥐"),
)

ITEM_NAMES: dict[str, str] = {"recovery": "회복 물약", "pass": "PASS"}

# 프론트 목업(src/data/map.ts)의 영역 색상 순서를 그대로 쓴다. 영역이 더 많으면 반복한다.
AREA_PALETTE: tuple[dict[str, str], ...] = (
    {"color": "#b6d9b8", "dark": "#638b66", "light": "#e8f3e3"},
    {"color": "#e1df9a", "dark": "#a5a25b", "light": "#f5f4d8"},
    {"color": "#e8c7a2", "dark": "#bd946d", "light": "#fbeddc"},
    {"color": "#d5c4e7", "dark": "#a68cbd", "light": "#f1e9f8"},
)
