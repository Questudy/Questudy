import pytest

from backend.question_validator import validate_question_count
from backend.question_validator import validate_questions

# 요청한 문제 수와 실제 문제 수가 일치하면 통과 
def test_question_count_success():
    questions = [{"id": "q001"}, {"id": "q002"}]

    validate_question_count(questions, 2)

# 요청한 문제 수와 실제 문제 수가 다를 경우 ValueError 발생 여부 검증
def test_question_count_failure():
    questions = [{"id": "q001"}, {"id": "q002"}]

    with pytest.raises(ValueError):
        validate_question_count(questions, 3)

# 정상 JSONL 데이터가 모든 검증 단계를 통과하는지 확인
def test_validate_questions_success():
    jsonl_text = (
        '{"id":"q001","document_id":"doc001","difficulty":"하",'
        '"question":"CPU의 역할은?","options":["연산","출력"],'
        '"answer_index":0,"explanation":"CPU는 연산을 수행합니다.",'
        '"source_page":1,"source_excerpt":"CPU는 연산을 수행한다."}'
    )

    page_texts = {1: "CPU는 연산을 수행한다."}

    result = validate_questions(
        jsonl_text,
        expected_document_id="doc001",
        total_pages=1,
        page_texts=page_texts,
        expected_count=1
    )

    assert len(result) == 1

# JSON 문법이 잘못된 데이터를 입력하면 ValueError가 발생하는지 검증
def test_invalid_json_syntax():
    jsonl_text = '{"id":"q001",}'

    with pytest.raises(ValueError):
        validate_questions(
            jsonl_text,
            expected_document_id="doc001",
            total_pages=1,
            page_texts={1: "CPU는 연산을 수행한다."},
            expected_count=1
        )

# 필수 필드가 누락된 문제를 입력하면 ValueError가 발생하는지 검증
def test_missing_required_field():
    jsonl_text = (
        '{"id":"q001","document_id":"doc001","difficulty":"하",'
        '"question":"CPU의 역할은?","options":["연산","출력"],'
        '"explanation":"CPU는 연산을 수행합니다.",'
        '"source_page":1,"source_excerpt":"CPU는 연산을 수행한다."}'
    )

    with pytest.raises(ValueError, match="answer_index"):
        validate_questions(
            jsonl_text,
            expected_document_id="doc001",
            total_pages=1,
            page_texts={1: "CPU는 연산을 수행한다."},
            expected_count=1
        )

# 여러 문제 중 하나라도 잘못되면 전체 검증이 실패하는지 확인
def test_validate_questions_partial_failure():
    jsonl_text = (
        '{"id":"q001","document_id":"doc001","difficulty":"하",'
        '"question":"CPU의 역할은?","options":["연산","출력"],'
        '"answer_index":0,"explanation":"CPU는 연산을 수행합니다.",'
        '"source_page":1,"source_excerpt":"CPU는 연산을 수행한다."}\n'
        '{"id":"q002","document_id":"doc001","difficulty":"최상",'
        '"question":"RAM의 역할은?","options":["임시 저장","화면 출력"],'
        '"answer_index":0,"explanation":"RAM은 임시 저장을 담당합니다.",'
        '"source_page":2,"source_excerpt":"RAM은 데이터를 임시 저장한다."}'
    )

    page_texts = {
        1: "CPU는 연산을 수행한다.",
        2: "RAM은 데이터를 임시 저장한다."
    }

    with pytest.raises(ValueError, match="2번째 줄"):
        validate_questions(
            jsonl_text,
            expected_document_id="doc001",
            total_pages=2,
            page_texts=page_texts,
            expected_count=2
        )