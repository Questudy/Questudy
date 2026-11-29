"""문제 생성 흐름 (지도 만들기용).

QS-6(`backend/question_generator.py`)의 범위 산정·문제 프롬프트를 그대로 쓰고, 그 위에 다음을 더한다.

- 응답 정리: LLM이 JSON을 코드 블록(```json)으로 감싸거나 JSON 배열로 돌려줘도 읽는다.
- 문제별 검사: 문제 하나가 틀려도 전체를 버리지 않는다. 엔진 로더(`engine.questions`, QS-5 검사 재사용)로
  문제마다 형식·쪽번호·발췌를 검사해 통과한 문제만 쓴다. 최소 개수(요청의 60%, 2개 이상)를 못 넘으면 실패.
- 묶음 생성: 쪽을 글자 수 기준으로 나눠 묶음마다 문제를 따로, 동시에 요청한다. 묶음마다 자기 쪽만 보내므로
  입력이 짧고, 쪽이 겹치지 않아 같은 내용의 문제가 덜 나온다. 실패한 묶음은 한 번 다시 요청한다.
- 노드 제목: 문제마다 핵심 개념(concept, 2~15자)을 받아 지도 노드 제목으로 쓴다.
- 발췌 맞추기: PDF 추출 글자에는 줄바꿈·공백이 섞여 있어 LLM이 옮긴 발췌와 공백만 다른 경우가 많다.
  공백을 무시하고 같은 문장이 그 쪽에 있으면 원문 그대로의 문자열로 바꿔 검사를 통과시킨다.

기능 명세 F1의 '두 번째 요청에서 일괄 생성'을 묶음 병렬 요청으로 바꾼 것이다 (생성 시간 단축).
자료 원문·프롬프트·응답은 로그에 남기지 않는다.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass

from engine.questions import QuestionDataError, load_question_sets

LLM = Callable[[str], str]

PAGES_CHARS_PER_BATCH = 6000
"""묶음 하나에 넣을 자료 글자 수 목표. 넘는 쪽은 다음 묶음으로 넘긴다."""
MAX_BATCHES = 6
MAX_WORKERS = 4
MIN_ACCEPT_RATIO = 0.6
"""요청한 문제 수 대비 최소로 받아들이는 비율."""

_FENCE = re.compile(r"^\s*```[a-zA-Z]*\s*$")
CONCEPT_RULE = """
추가 규칙:
25. 각 문제에 concept 필드를 넣으세요. 문제가 다루는 핵심 개념을 2~15자 한국어 명사구로 적습니다 (예: "관계 대수", "캐시 미스").
26. 출력에는 문제 JSON 줄 외에 다른 글을 쓰지 마세요.
"""


class GenerationError(Exception):
    """생성 실패. code는 화면이 안내를 고르는 값이다."""

    def __init__(self, code: str, message: str, detail: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail


@dataclass
class Batch:
    index: int
    pages: dict[int, str]
    count: int


# --------------------------------------------------------------------------- 응답 정리
def strip_fences(text: str) -> str:
    """코드 블록 표시(```json, ```)를 지운다."""
    return "\n".join(line for line in text.strip().splitlines() if not _FENCE.match(line)).strip()


def scope_json(text: str) -> str:
    """범위 산정 응답에서 JSON 객체 하나를 꺼낸다. 앞뒤 설명이나 코드 블록이 있어도 된다."""
    cleaned = strip_fences(text)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    return cleaned[start:end + 1] if 0 <= start < end else cleaned


def question_rows(text: str) -> tuple[list[dict], int]:
    """문제 응답(JSONL 또는 JSON 배열)을 dict 목록으로. 읽지 못한 줄 수를 함께 돌려준다."""
    cleaned = strip_fences(text)
    if cleaned.startswith("["):
        try:
            data = json.loads(cleaned)
            rows = [r for r in data if isinstance(r, dict)]
            return rows, len(data) - len(rows)
        except json.JSONDecodeError:
            pass
    rows, bad = [], 0
    for line in cleaned.splitlines():
        line = line.strip().rstrip(",")
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            bad += 1
            continue
        if isinstance(row, dict):
            rows.append(row)
        else:
            bad += 1
    return rows, bad


# --------------------------------------------------------------------------- 묶음 나누기
def plan_batches(page_texts: dict[int, str], total: int) -> list[Batch]:
    """쪽을 순서대로 글자 수 기준 묶음으로 나누고, 묶음마다 글자 수에 비례해 문제 수를 나눈다."""
    pages = sorted(page_texts.items())
    size = sum(len(t) for _, t in pages)
    wanted = min(MAX_BATCHES, max(1, math.ceil(size / PAGES_CHARS_PER_BATCH)), total)
    target = size / wanted
    groups: list[dict[int, str]] = [{}]
    filled = 0
    for number, text in pages:
        if groups[-1] and filled >= target and len(groups) < wanted:
            groups.append({})
            filled = 0
        groups[-1][number] = text
        filled += len(text)
    sizes = [sum(len(t) for t in g.values()) for g in groups]
    counts = [max(1, round(total * s / size)) for s in sizes]
    # 반올림 오차를 가장 큰 묶음에서 맞춘다
    counts[sizes.index(max(sizes))] += total - sum(counts)
    return [Batch(i, g, c) for i, (g, c) in enumerate(zip(groups, counts)) if c > 0]


# --------------------------------------------------------------------------- 생성
def estimate(document_id: str, page_texts: dict[int, str], level: str, llm: LLM) -> dict:
    """QS-6 범위 산정. 응답의 코드 블록·설명은 걷어 내고 읽는다."""
    from backend.question_generator import estimate_scope

    return estimate_scope(document_id, page_texts, level, lambda prompt: scope_json(llm(prompt)))


def generate(
    document_id: str,
    page_count: int,
    page_texts: dict[int, str],
    total: int,
    level: str,
    llm: LLM,
    on_progress: Callable[[int], None] | None = None,
) -> list[dict]:
    """문제 total개를 묶음으로 나눠 동시에 만들고, 검사를 통과한 문제 목록을 돌려준다."""
    batches = plan_batches(page_texts, total)
    accepted: list[dict] = []
    problems: list[str] = []

    def run(batch: Batch) -> tuple[Batch, list[dict], list[str]]:
        rows, notes = _ask(batch, document_id, page_count, level, llm)
        if len(rows) < math.ceil(batch.count * MIN_ACCEPT_RATIO):
            # 모자라면 한 번 더 요청해 합친다 (같은 쪽이므로 겹치는 문제는 아래에서 걸러진다)
            more, more_notes = _ask(batch, document_id, page_count, level, llm, attempt=2)
            rows, notes = rows + more, notes + more_notes
        return batch, _dedupe(rows)[: batch.count], notes

    with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(batches))) as pool:
        futures = [pool.submit(run, b) for b in batches]
        for future in as_completed(futures):
            try:
                _, rows, notes = future.result()
            except Exception as exc:  # noqa: BLE001 - 한 묶음의 통신 실패는 다른 묶음 결과로 버틴다
                problems.append(f"{type(exc).__name__}: {exc}"[:200])
                continue
            accepted.extend(rows)
            problems.extend(notes)
            if on_progress:
                on_progress(len(accepted))

    accepted = _dedupe(accepted)
    minimum = max(2, math.ceil(total * MIN_ACCEPT_RATIO))
    if len(accepted) < minimum:
        raise GenerationError(
            "invalid_questions",
            "AI가 만든 문제 중 검사를 통과한 문제가 너무 적어요. 다시 시도해 주세요.",
            f"통과 {len(accepted)}/{total}개 (최소 {minimum}). " + " / ".join(problems[:3]),
        )
    for i, row in enumerate(sorted(accepted, key=lambda r: r["source_page"]), 1):
        row["id"] = f"q{i:03d}"
    return accepted


def _ask(batch: Batch, document_id: str, page_count: int, level: str, llm: LLM, attempt: int = 1) -> tuple[list[dict], list[str]]:
    from backend.question_generator import build_question_prompt

    prompt = build_question_prompt(document_id, batch.pages, batch.count, level) + CONCEPT_RULE
    rows, unreadable = question_rows(llm(prompt))
    notes = [f"묶음 {batch.index + 1}: 읽지 못한 줄 {unreadable}개"] if unreadable else []
    cleaned = []
    for i, row in enumerate(rows):
        row = dict(row)
        # 메타 정보는 요청 값으로 맞춘다 (LLM이 다르게 적어도 문제 내용과는 무관)
        row["id"] = f"b{batch.index}-{attempt}-{i}"
        row["document_id"] = document_id
        row["difficulty"] = level
        _fit_excerpt(row, batch.pages)
        concept = row.get("concept")
        if isinstance(concept, str) and 2 <= len(concept.strip()) <= 15:
            row["concept"] = concept.strip()
        else:
            row.pop("concept", None)
        cleaned.append(row)
    if not cleaned:
        return [], notes + [f"묶음 {batch.index + 1}: 문제를 읽지 못했어요"]
    try:
        sets = load_question_sets(
            {"document_id": document_id, "page_count": page_count, "questions": cleaned},
            page_count=page_count, page_texts=batch.pages, skip_invalid=True,
        )
    except QuestionDataError as exc:
        return [], notes + [f"묶음 {batch.index + 1}: {exc}"[:200]]
    kept = [json.loads(q.to_jsonl_line()) for s in sets for q in s.questions]
    skipped = sum(len(s.skipped) for s in sets)
    if skipped:
        first = next((d.get("message", "") for s in sets for d in s.skipped), "")
        notes.append(f"묶음 {batch.index + 1}: 검사에서 뺀 문제 {skipped}개 ({first})"[:200])
    return kept, notes


def _fit_excerpt(row: dict, pages: dict[int, str]) -> None:
    """발췌가 공백만 다르게 쪽 원문에 있으면 원문 문자열로 바꾼다. 없으면 그대로 둔다(검사에서 걸러진다)."""
    excerpt, page = row.get("source_excerpt"), row.get("source_page")
    text = pages.get(page) if isinstance(page, int) else None
    if not isinstance(excerpt, str) or not text or excerpt in text:
        return
    words = excerpt.split()
    if not words:
        return
    match = re.search(r"\s*".join(re.escape(w) for w in words), text)
    if match:
        row["source_excerpt"] = match.group(0)


def _dedupe(rows: list[dict]) -> list[dict]:
    """같은 질문 문장의 문제는 하나만 남긴다."""
    seen: set[str] = set()
    out = []
    for row in rows:
        key = re.sub(r"\s+", " ", row["question"]).strip()
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out
