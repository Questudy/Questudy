import pytest

from engine.game import GameConfig, generate_map, new_play_state
from engine.game.simulate import synthetic_source


@pytest.fixture
def small_map():
    """가짜 문제 12개로 만든 작은 지도 (전투 노드 5개, 노드당 몬스터 2~3마리). 난이도 4, 시드 고정."""
    return generate_map([synthetic_source(12)], difficulty=2, seed=3)


@pytest.fixture
def make_map():
    def factory(questions=12, *, seed=3, difficulty=2, **config):
        return generate_map([synthetic_source(questions)], difficulty=difficulty, seed=seed, config=GameConfig(**config))

    return factory


@pytest.fixture
def fresh(small_map):
    return new_play_state(small_map)
