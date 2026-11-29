import json

import pytest

from backend import generation
from backend.generation import GenerationError, generate, plan_batches, question_rows, scope_json

PAGES = {
    1: "캐시는 자주 쓰는 데이터의 사본을\n저장한다. 캐시 적중이면 빠르다.",
    2: "캐시 미스가 발생하면 다음 메모리 계층에서 데이터를 찾는다.",
}


def row(i, page=1, excerpt="캐시는 자주 쓰는 데이터의 사본을 저장한다.", **extra):
    base = {"id": "x", "document_id": "wrong", "difficulty": "상", "question": f"질문 {i}?",
            "options": ["가", "나", "다", "라"], "answer_index": 0, "explanation": "해설",
            "source_page": page, "source_excerpt": excerpt}
    return {**base, **extra}


def llm_returning(*answers):
    calls = []

    def call(prompt):
        calls.append(prompt)
        return answers[min(len(calls), len(answers)) - 1]

    return call, calls


def test_scope_json_ignores_fences_and_prose():
    text = '분석 결과입니다.\n```json\n{"can_generate": true, "recommended_node_count": 2, "reason": "충분"}\n```'
    assert json.loads(scope_json(text))["recommended_node_count"] == 2


def test_question_rows_reads_fenced_jsonl_and_arrays():
    lines = "```jsonl\n" + "\n".join(json.dumps(row(i)) for i in range(2)) + "\n잘못된 줄\n```"
    rows, bad = question_rows(lines)
    assert len(rows) == 2 and bad == 1
    rows, bad = question_rows(json.dumps([row(1), row(2)]))
    assert len(rows) == 2 and bad == 0


def test_bad_questions_are_dropped_and_metadata_is_fixed():
    good = [row(i, excerpt="캐시는 자주 쓰는 데이터의 사본을 저장한다.", concept="  캐시 사본  ") for i in range(4)]
    bad = row(9, excerpt="자료에 없는 문장")
    llm, _ = llm_returning("\n".join(json.dumps(r, ensure_ascii=False) for r in [*good, bad]))
    out = generate("doc-1", 2, PAGES, 5, "중", llm)
    assert len(out) == 4  # 발췌가 없는 문제만 빠지고 나머지는 쓴다 (최소 60%)
    assert all(q["document_id"] == "doc-1" and q["difficulty"] == "중" for q in out)
    assert out[0]["concept"] == "캐시 사본" and [q["id"] for q in out] == ["q001", "q002", "q003", "q004"]
    # 줄바꿈이 섞인 원문과 공백만 다른 발췌는 원문 문자열로 맞춘다
    assert out[0]["source_excerpt"] == "캐시는 자주 쓰는 데이터의 사본을\n저장한다."


def test_too_few_valid_questions_fail_with_reason():
    llm, calls = llm_returning(json.dumps(row(1, excerpt="없는 문장"), ensure_ascii=False))
    with pytest.raises(GenerationError) as err:
        generate("doc-1", 2, PAGES, 4, "하", llm)
    assert err.value.code == "invalid_questions" and "통과 0/4" in err.value.detail
    assert len(calls) == 2  # 모자라면 한 번 더 요청한다


def test_duplicate_questions_and_bad_concepts_are_cleaned():
    rows = [row(1, concept="가"), row(1), row(2, concept=7)]
    llm, _ = llm_returning("\n".join(json.dumps(r, ensure_ascii=False) for r in rows))
    out = generate("doc-1", 2, PAGES, 2, "하", llm)
    assert len(out) == 2 and all("concept" not in q for q in out)


def test_long_material_is_split_into_page_batches(monkeypatch):
    monkeypatch.setattr(generation, "PAGES_CHARS_PER_BATCH", 100)
    pages = {n: "가" * 100 for n in range(1, 7)}
    batches = plan_batches(pages, 12)
    assert len(batches) == 6 and sum(b.count for b in batches) == 12
    assert [sorted(b.pages) for b in batches] == [[n] for n in range(1, 7)]
    assert len(plan_batches(pages, 2)) == 2  # 문제 수보다 묶음이 많지 않게


def test_batches_only_send_their_own_pages(monkeypatch):
    monkeypatch.setattr(generation, "PAGES_CHARS_PER_BATCH", 30)
    prompts = []

    def llm(prompt):
        prompts.append(prompt)
        page = 1 if "[페이지 1]" in prompt else 2
        excerpt = "캐시 미스가 발생하면" if page == 2 else "캐시 적중이면 빠르다."
        return "\n".join(json.dumps(row(f"{page}-{i}", page=page, excerpt=excerpt), ensure_ascii=False) for i in range(2))

    out = generate("doc-1", 2, PAGES, 4, "중", llm, on_progress=lambda n: None)
    assert len(prompts) == 2 and all(("[페이지 1]" in p) != ("[페이지 2]" in p) for p in prompts)
    assert sorted(q["source_page"] for q in out) == [1, 1, 2, 2]
    assert all("concept" in p for p in prompts)
