import pytest
from pypdf import PdfReader

from engine.questions import load_question_sets
from engine.samples import sample_page_texts
from engine.testgen import BLANK, NotEnoughTextError, make_test_questions
from engine.tests.test_cli import ROOT


def pdf_pages(name):
    reader = PdfReader(ROOT / "tests" / "fixtures" / name)
    return {n: page.extract_text() for n, page in enumerate(reader.pages, start=1)}


@pytest.mark.parametrize("pages", [pdf_pages("cache-text.pdf"), pdf_pages("cache-mixed.pdf"), sample_page_texts()])
def test_test_questions_pass_qs5_with_real_excerpts(pages):
    questions = make_test_questions("doc", pages, title="자료")
    assert len(questions) >= 2
    # AI 결과와 같은 경로로 검사: QS-5 필드 검사 + 쪽번호 범위 + 발췌가 그 쪽 원문에 있는지
    sets = load_question_sets({"document_id": "doc", "page_count": max(pages), "questions": questions}, page_texts=pages)
    assert len(sets[0].questions) == len(questions)
    for q in questions:
        answer = q["options"][q["answer_index"]]
        assert BLANK in q["question"] and answer not in q["question"].split("—", 1)[1]
        assert len(set(q["options"])) == len(q["options"]) >= 2
        assert q["source_excerpt"].replace(answer, BLANK) in q["question"]
        assert q["question"].startswith("[테스트]")


def test_blanks_and_options_are_nouns_not_verb_forms():
    questions = make_test_questions("doc", sample_page_texts())
    words = {o for q in questions for o in q["options"]}
    assert {"프로세스", "스레드", "CPU"} <= words
    assert not {w for w in words if w.endswith(("다", "는", "하", "되", "하지", "하므"))}


def test_same_input_same_questions_and_limit():
    pages = sample_page_texts()
    assert make_test_questions("doc", pages, seed=3) == make_test_questions("doc", pages, seed=3)
    assert len(make_test_questions("doc", pages, limit=5)) == 5


@pytest.mark.parametrize("pages", [pdf_pages("cache-scan.pdf"), {1: ""}, {1: "짧은 글"}])
def test_pdf_without_enough_text_is_reported(pages):
    with pytest.raises(NotEnoughTextError) as err:
        make_test_questions("doc", pages, title="스캔.pdf")
    assert err.value.to_dict()["code"] == "not_enough_text" and "스캔.pdf" in err.value.message
