"""데모·테스트용 샘플: AI가 넘겨줄 문제 JSON의 예시.

- sample_questions.jsonl : QS-5 형식 문제 24개. AI 담당자에게 보여 줄 출력 예시이기도 하다.
  문제마다 QS-5의 difficulty(하·중·상) 값이 있지만 게임은 쓰지 않는다. 지도 난이도(하·중·상)는 지도를 만들 때 고른다.
- sample_pages.json      : 위 문제의 근거가 되는 자료(운영체제 6쪽)의 쪽별 텍스트. 발췌 검사에 쓴다.
엔진 검증용으로 직접 작성한 공유 가능한 자료이며, 실제 강의 자료나 사용자 자료가 아니다.
"""

from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources

from ..questions import QuestionSet, load_question_set


def sample_jsonl() -> str:
    return resources.files(__package__).joinpath("sample_questions.jsonl").read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def _pages() -> dict:
    return json.loads(resources.files(__package__).joinpath("sample_pages.json").read_text(encoding="utf-8"))


def sample_page_texts() -> dict[int, str]:
    return {int(k): v for k, v in _pages()["pages"].items()}


def sample_question_set() -> QuestionSet:
    """샘플 JSONL을 실제 입력과 같은 경로(QS-5 검사 + 쪽번호·발췌 검사)로 읽는다."""
    meta = _pages()
    return load_question_set(
        sample_jsonl(),
        title=meta["title"],
        file_name=meta["file_name"],
        page_count=meta["page_count"],
        page_texts=sample_page_texts(),
    )
