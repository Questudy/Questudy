import json

import pytest

from engine.questions import (
    QuestionDataError,
    load_question_set,
    load_question_sets,
    questions_to_jsonl,
)
from engine.samples import sample_jsonl, sample_page_texts, sample_question_set

PAGES = {1: "CPU는 연산을 수행한다.", 2: "RAM은 데이터를 임시 저장한다."}


def q(**overrides):
    base = {
        "id": "q001", "document_id": "doc001", "difficulty": "하", "question": "CPU의 역할은?",
        "options": ["연산", "출력"], "answer_index": 0, "explanation": "CPU는 연산을 수행합니다.",
        "source_page": 1, "source_excerpt": "CPU는 연산을 수행한다.",
    }
    base.update(overrides)
    return base


def jsonl(*rows):
    return "\n".join(json.dumps(r, ensure_ascii=False) for r in rows)


def test_qs5_example_jsonl_is_accepted():
    # backend/question_validator.py의 예시와 같은 입력
    text = jsonl(q(), q(id="q002", difficulty="중", question="RAM의 역할은?", options=["임시 저장", "화면 출력"],
                    explanation="RAM은 데이터를 임시 저장합니다.", source_page=2, source_excerpt="RAM은 데이터를 임시 저장한다."))
    qs = load_question_set(text, page_count=10, page_texts=PAGES, title="컴퓨터 구조")
    assert qs.document_id == "doc001" and qs.title == "컴퓨터 구조" and qs.page_count == 10
    assert [x.id for x in qs.questions] == ["q001", "q002"] and qs.counts() == {"하": 1, "중": 1}
    assert qs.difficulty_level is None  # 지도 난이도는 따로 고른다


@pytest.mark.parametrize("shape", ["jsonl", "array", "wrapper", "bytes_bom"])
def test_accepted_input_shapes(shape):
    rows = [q(), q(id="q002")]
    data = {
        "jsonl": jsonl(*rows),
        "array": rows,
        "wrapper": {"document_id": "doc001", "title": "자료", "page_count": 3, "questions": rows},
        "bytes_bom": ("﻿" + jsonl(*rows) + "\n").encode("utf-8"),
    }[shape]
    qs = load_question_set(data)
    assert len(qs.questions) == 2 and qs.document_id == "doc001"


def test_all_qs5_errors_are_collected_with_locations():
    rows = [
        q(id="a"),
        q(id="b", difficulty="최상"),
        q(id="c", answer_index=5),
        q(id="d", options=["하나"]),
        q(id="e", question="  "),
        {k: v for k, v in q(id="f").items() if k != "explanation"},
        q(id="g", source_page="1"),
        q(id="a"),
    ]
    with pytest.raises(QuestionDataError) as err:
        load_question_set(jsonl(*rows))
    messages = [(i.where, i.message) for i in err.value.issues]
    assert messages[0] == ("2번째 줄", "난이도 오류: 최상")
    assert [m for _, m in messages][1:] == [
        "정답 인덱스 오류: 5",
        "보기 개수 오류: 최소 2개가 필요합니다.",
        "빈 문자열 오류: question",
        "필수 필드 누락: explanation",
        "자료형 오류: source_page는 int이어야 합니다.",
        "문제 ID 'a'가 중복되었습니다 (이미 1번째 줄에 있음).",
    ]
    assert err.value.to_dict()["code"] == "invalid_question_data"


def test_jsonl_syntax_errors_use_qs5_parser():
    with pytest.raises(QuestionDataError) as err:
        load_question_set(jsonl(q()) + "\n\n" + jsonl(q(id="q2")))
    assert "빈 줄" in err.value.message
    with pytest.raises(QuestionDataError):
        load_question_set('{"id": "x"}\n{broken')
    with pytest.raises(QuestionDataError):
        load_question_set("   ")


def test_page_range_and_excerpt_checks_when_pages_are_known():
    rows = [q(), q(id="q2", source_page=9), q(id="q3", source_excerpt="CPU는 그래픽을 그린다.")]
    with pytest.raises(QuestionDataError) as err:
        load_question_set(jsonl(*rows), page_count=2, page_texts=PAGES)
    assert [i.question_id for i in err.value.issues] == ["q2", "q3"]
    assert "페이지 범위 오류" in err.value.issues[0].message and "출처 문장 불일치" in err.value.issues[1].message
    # 쪽 정보가 없으면 이 검사는 건너뛴다
    assert len(load_question_set(jsonl(*rows)).questions) == 3


def test_skip_invalid_keeps_good_questions():
    qs = load_question_set(jsonl(q(), q(id="bad", answer_index=9), q(id="q3")), skip_invalid=True)
    assert [x.id for x in qs.questions] == ["q001", "q3"]
    assert qs.skipped[0]["question_id"] == "bad"


def test_wrapper_document_id_must_match_questions():
    with pytest.raises(QuestionDataError) as err:
        load_question_set({"document_id": "other", "questions": [q()]})
    assert "문서 ID 불일치" in err.value.message


def test_multiple_documents_become_separate_sets():
    rows = [q(), q(id="x1", document_id="doc002"), q(id="q2")]
    sets = load_question_sets(jsonl(*rows))
    assert [(s.document_id, len(s.questions)) for s in sets] == [("doc001", 2), ("doc002", 1)]
    sets = load_question_sets({"documents": [
        {"document_id": "d1", "title": "운영체제", "questions": [q(id="a", document_id="d1")]},
        {"document_id": "d2", "title": "자료구조", "questions": [q(id="b", document_id="d2")]},
    ]})
    assert [s.title for s in sets] == ["운영체제", "자료구조"]
    with pytest.raises(QuestionDataError):
        load_question_set(jsonl(*rows))  # 하나만 기대하는 함수


def test_material_lookup_supplies_pages():
    calls = []

    def lookup(document_id):
        calls.append(document_id)
        return 2, PAGES

    with pytest.raises(QuestionDataError):
        load_question_set(jsonl(q(source_page=3)), material_lookup=lookup)
    assert calls == ["doc001"]


def test_concept_is_optional_and_round_trips():
    qs = load_question_set(jsonl(q(concept="CPU"), q(id="q2")))
    assert [x.concept for x in qs.questions] == ["CPU", ""]
    assert load_question_set(questions_to_jsonl(qs.questions)).questions == qs.questions
    with pytest.raises(QuestionDataError):
        load_question_set(jsonl(q(concept=3)))


# --------------------------------------------------------------------------- 잘못된 입력은 위치·사유와 함께 거절 (리뷰 반영)
BAD_VALUES = [None, True, 1.5, -1, 0, "", "six", [], {}, ["a"]]


def test_reviewed_cases_are_rejected_with_location():
    with pytest.raises(QuestionDataError) as err:
        load_question_set({"document_id": "doc001", "page_count": "six", "questions": [q()]})
    assert [(i.where, "page_count" in i.message) for i in err.value.issues] == [("자료 정보", True)]

    with pytest.raises(QuestionDataError) as err:
        load_question_set(jsonl(q(), q(id="q2", concept=None)))
    issue = err.value.issues[0]
    assert (issue.where, issue.question_id) == ("2번째 줄", "q2") and "concept" in issue.message

    # 쪽수를 몰라도 근거 쪽번호는 1 이상이어야 한다
    for page in (0, -3):
        with pytest.raises(QuestionDataError) as err:
            load_question_set(jsonl(q(source_page=page)))
        assert "source_page는 1 이상" in err.value.issues[0].message


@pytest.mark.parametrize("field", ["document_id", "title", "file_name", "page_count", "difficulty_level", "level"])
@pytest.mark.parametrize("value", [v for v in BAD_VALUES if not isinstance(v, str)] + ["six"])
def test_wrapper_fields_must_have_the_right_type(field, value):
    data = {"document_id": "doc001", "questions": [q()], field: value}
    if field in ("title", "file_name") and isinstance(value, str):
        assert load_question_set(data).questions  # 문자열이면 된다
        return
    with pytest.raises(QuestionDataError) as err:
        load_question_set(data)
    issue = err.value.issues[0]
    if field == "document_id" and value == "six":  # 형식은 맞지만 문제의 document_id와 다르다
        assert issue.where == "questions[0]" and "문서 ID 불일치" in issue.message
    else:
        assert issue.where == "자료 정보" and field in issue.message


def test_wrapper_errors_are_fatal_even_with_skip_invalid():
    data = {"documents": [
        {"document_id": "d1", "page_count": 0, "questions": [q(id="a", document_id="d1")]},
        {"document_id": "d2", "questions": [q(id="b", document_id="d2")]},
    ]}
    with pytest.raises(QuestionDataError) as err:
        load_question_sets(data, skip_invalid=True)
    assert err.value.issues[0].where == "documents[0]"


@pytest.mark.parametrize("field", ["id", "document_id", "difficulty", "question", "options", "answer_index", "explanation", "source_page", "source_excerpt", "concept"])
@pytest.mark.parametrize("value", BAD_VALUES)
def test_any_field_value_gives_a_result_or_a_data_issue(field, value):
    """어떤 값이 들어와도 정상 결과나 QuestionDataError(→ 422)만 나온다. 다른 예외(→ 500)가 나면 실패."""
    try:
        load_question_sets(jsonl(q(**{field: value}), q(id="q2")))
    except QuestionDataError as err:
        assert err.issues and all(i.message and i.where for i in err.issues)


def test_map_difficulty_level_can_come_with_the_wrapper_object():
    qs = load_question_set({"document_id": "doc001", "difficulty_level": 3, "questions": [q()]})
    assert qs.difficulty_level == 3
    assert load_question_set({"document_id": "doc001", "level": 1, "questions": [q()]}).difficulty_level == 1
    assert load_question_set({"document_id": "doc001", "difficulty_level": "중", "questions": [q()]}).difficulty_level == 2
    for bad in (0, 4, "7", "최상", 2.5, True, None):
        with pytest.raises(QuestionDataError) as err:
            load_question_set({"document_id": "doc001", "difficulty_level": bad, "questions": [q()]})
        assert "difficulty_level" in err.value.issues[0].message


def test_sample_is_valid_ai_output():
    qs = sample_question_set()
    assert qs.counts() == {"하": 8, "중": 8, "상": 8}
    pages = sample_page_texts()
    assert all(x.source_excerpt in pages[x.source_page] for x in qs.questions)
    # 팀원의 QS-5 통합 검증 함수도 그대로 통과한다
    from backend.question_validator import validate_questions

    assert len(validate_questions(sample_jsonl().strip(), "sample-os", 6, pages, 24)) == 24
