"""Questudy 엔진: 게임 시스템.

AI가 만든 문제 JSON(QS-5 형식)을 받아 지도를 만들고 게임 규칙을 판정하는 Python 패키지다.
문제 생성(AI)과 PDF 처리는 다른 담당이 맡고, 엔진은 그 결과만 입력으로 받는다.
백엔드는 이 패키지의 함수를 호출해 판정 결과를 받고, 저장과 HTTP 응답만 담당한다.

    from engine.questions import load_question_sets
    from engine.game import generate_map, new_play_state, apply_action, build_snapshot, build_result

자세한 연결 방법은 engine/README.md를 따른다.
"""

__version__ = "0.3.0"
