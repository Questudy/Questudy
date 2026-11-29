"""AI가 넘겨준 문제 JSON을 게임 입력으로 읽는다.

문제 생성(AI)은 다른 담당자가 맡고, 엔진은 그 결과만 받는다. 문제 하나의 형식은 QS-5
(`backend/question_validator.py`) 규격이며, 검사도 QS-5 함수를 그대로 호출해 같은 규칙으로 판정한다.

문제 객체
    필수: id, document_id, difficulty, question, options(문자열 2개 이상),
          answer_index(0부터), explanation, source_page(1부터), source_excerpt
          difficulty 값의 규칙은 QS-5를 따른다 (현재 하/중/상). 게임은 이 값을 쓰지 않는다.
    선택: concept  — 핵심 개념(2~15자). 있으면 지도 노드 제목으로 쓴다. 없으면 '3–4쪽 도전'처럼 표시한다.

지도 난이도(1~10)는 지도를 만들 때 사용자가 고르는 값이다 (팀 결정 2026-11-29). generate_map(difficulty=)으로
넘기거나, 아래 3)·4) 객체에 "difficulty_level": 7처럼 넣는다.

받을 수 있는 모양 (아무거나)
    1) JSONL 텍스트: 한 줄에 문제 하나 (QS-5와 같음)
    2) JSON 배열: [문제, 문제, ...]
    3) JSON 객체: {"document_id", "title", "file_name", "page_count", "difficulty_level", "questions": [...]}
    4) {"documents": [3번 객체, ...]}  — 자료 여러 개
문제의 document_id가 다르면 자료별로 나눠 지도 영역을 따로 만든다.

쪽수(page_count)·쪽별 텍스트(page_texts)를 알면 QS-5의 쪽번호 범위·발췌 일치 검사도 한다.
QS-4로 올린 자료라면 document_id가 material_id이므로 `backend.materials.load_material()`로 얻을 수 있다
(개발 서버는 자동으로 찾아 쓴다).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from backend import question_validator as qs5


class Question(BaseModel):
    """QS-5 검사를 통과한 문제 하나."""

    model_config = ConfigDict(extra="ignore")

    id: str
    document_id: str
    difficulty: str | int
    """QS-5가 허용한 값을 그대로 보관한다. 게임 규칙에는 쓰지 않는다."""
    question: str
    options: list[str]
    answer_index: int
    explanation: str
    source_page: int
    source_excerpt: str
    concept: str = ""

    def to_jsonl_line(self) -> str:
        # concept가 비어 있으면 뺀다 (QS-5는 빈 문자열 필드를 거절한다)
        return json.dumps(self.model_dump(exclude={"concept"} if not self.concept else set()), ensure_ascii=False)


def questions_to_jsonl(questions: list[Question]) -> str:
    return "\n".join(q.to_jsonl_line() for q in questions) + ("\n" if questions else "")


class QuestionSet(BaseModel):
    """자료 하나의 문제 묶음. 지도에서 영역 하나가 된다."""

    document_id: str
    title: str
    file_name: str = ""
    page_count: int = 0
    difficulty_level: int | None = None
    """입력 JSON에 들어 있던 지도 난이도(1~10). 없으면 generate_map(difficulty=)으로 받는다."""
    questions: list[Question]
    skipped: list[dict] = Field(default_factory=list)
    """skip_invalid=True로 읽었을 때 빠진 문제와 사유."""

    def counts(self) -> dict[str, int]:
        """문제의 difficulty 값별 개수 (표시용)."""
        result: dict[str, int] = {}
        for q in self.questions:
            result[str(q.difficulty)] = result.get(str(q.difficulty), 0) + 1
        return result


@dataclass
class DataIssue:
    message: str
    where: str = ""
    """'3번째 줄', 'questions[2]'처럼 입력에서의 위치."""
    question_id: str | None = None

    def to_dict(self) -> dict[str, str | None]:
        return {"where": self.where, "question_id": self.question_id, "message": self.message}

    def __str__(self) -> str:
        prefix = " ".join(p for p in (self.where, f"(문제 ID: {self.question_id})" if self.question_id else "") if p)
        return f"{prefix}: {self.message}" if prefix else self.message


class QuestionDataError(Exception):
    """문제 JSON을 게임에 쓸 수 없을 때. issues에 문제별 사유가 모두 들어 있다."""

    code = "invalid_question_data"

    def __init__(self, issues: list[DataIssue]) -> None:
        self.issues = issues
        head = str(issues[0]) if issues else "문제 데이터가 올바르지 않습니다."
        more = f" 외 {len(issues) - 1}건" if len(issues) > 1 else ""
        self.message = f"문제 데이터 오류: {head}{more}"
        super().__init__(self.message)

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "issues": [i.to_dict() for i in self.issues]}


MaterialLookup = Callable[[str], "tuple[int, dict[int, str]] | None"]
"""document_id → (쪽수, {쪽번호: 텍스트}). 모르면 None."""


# --------------------------------------------------------------------------- 입력 정리
def _decode(data: str | bytes) -> str:
    if isinstance(data, bytes):
        try:
            data = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise QuestionDataError([DataIssue("UTF-8 텍스트 파일이어야 합니다.")]) from None
    return data.lstrip("﻿").strip()


def _documents(data) -> list[tuple[dict, list[tuple[str, object]]]]:
    """입력을 [(자료 정보, [(위치, 문제 원본)])]로 바꾼다."""
    if isinstance(data, (str, bytes)):
        text = _decode(data)
        if not text:
            raise QuestionDataError([DataIssue("문제 데이터가 비어 있습니다.")])
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = None
        if parsed is None:  # 전체가 JSON 하나가 아니면 JSONL로 읽는다
            try:
                rows = qs5.parse_jsonl(text)  # QS-5와 같은 JSONL 규칙 (빈 줄·문법 오류 거절)
            except ValueError as exc:
                raise QuestionDataError([DataIssue(str(exc))]) from None
            return [({}, [(f"{i}번째 줄", row) for i, row in enumerate(rows, start=1)])]
        data = parsed

    if isinstance(data, list):
        return [({}, [(f"{i}번째 문제", row) for i, row in enumerate(data, start=1)])]
    if isinstance(data, dict):
        if "documents" in data:
            docs = data["documents"]
            if not isinstance(docs, list) or not docs:
                raise QuestionDataError([DataIssue("documents는 자료 객체의 목록이어야 합니다.")])
            result = []
            for n, doc in enumerate(docs, start=1):
                if not isinstance(doc, dict) or not isinstance(doc.get("questions"), list):
                    raise QuestionDataError([DataIssue(f"documents[{n - 1}]에 questions 목록이 없습니다.")])
                meta = {k: v for k, v in doc.items() if k != "questions"}
                result.append((meta, [(f"documents[{n - 1}].questions[{i}]", row) for i, row in enumerate(doc["questions"])]))
            return result
        if "questions" in data:
            if not isinstance(data["questions"], list):
                raise QuestionDataError([DataIssue("questions는 문제 객체의 목록이어야 합니다.")])
            meta = {k: v for k, v in data.items() if k != "questions"}
            return [(meta, [(f"questions[{i}]", row) for i, row in enumerate(data["questions"])])]
        return [({}, [("1번째 문제", data)])]  # 문제 하나만 담긴 객체
    raise QuestionDataError([DataIssue("JSON 배열, JSONL 텍스트, 또는 questions를 가진 객체여야 합니다.")])


def _strip_line(message: str) -> str:
    """QS-5가 붙이는 '1번째 줄: ' 접두어를 뗀다 (한 문제씩 검사하므로 줄 번호가 의미 없음)."""
    head, sep, rest = message.partition(": ")
    return rest if sep and head.endswith("번째 줄") else message


# --------------------------------------------------------------------------- 읽기
def load_question_sets(
    data: str | bytes | list | dict,
    *,
    title: str | None = None,
    file_name: str | None = None,
    page_count: int | None = None,
    page_texts: dict[int, str] | None = None,
    material_lookup: MaterialLookup | None = None,
    skip_invalid: bool = False,
) -> list[QuestionSet]:
    """AI 결과 JSON을 검사하고 자료별 문제 묶음으로 돌려준다.

    title·file_name·page_count·page_texts 인자는 입력에 자료 정보가 없을 때 쓴다(자료가 하나일 때).
    문제가 하나라도 잘못되면 QuestionDataError로 모든 사유를 알려 준다.
    skip_invalid=True이면 잘못된 문제만 빼고 진행하며, 빠진 문제는 QuestionSet.skipped에 남긴다.
    """
    issues: list[DataIssue] = []
    groups: dict[str, dict] = {}
    seen_ids: dict[str, str] = {}

    for meta, rows in _documents(data):
        meta_doc = meta.get("document_id") or meta.get("material_id")
        for where, raw in rows:
            qid = str(raw.get("id")) if isinstance(raw, dict) and raw.get("id") is not None else None
            problem = _check_one(raw)
            doc_id = raw.get("document_id") if isinstance(raw, dict) else None
            if problem is None and meta_doc is not None:
                try:
                    qs5.validate_document_id([raw], str(meta_doc))
                except ValueError as exc:
                    problem = _strip_line(str(exc))
            if problem is None and qid in seen_ids:
                problem = f"문제 ID '{qid}'가 중복되었습니다 (이미 {seen_ids[qid]}에 있음)."
            key = str(doc_id if isinstance(doc_id, str) and doc_id.strip() else meta_doc or "")
            group = groups.setdefault(key, {"meta": dict(meta), "rows": [], "skipped": []})
            if problem is not None:
                issue = DataIssue(problem, where, qid)
                issues.append(issue)
                group["skipped"].append(issue.to_dict())
                continue
            seen_ids[qid] = where
            group["rows"].append((where, raw))

    single = len(groups) == 1
    sets: list[QuestionSet] = []
    for index, (doc_id, group) in enumerate(groups.items(), start=1):
        meta = group["meta"]
        lookup = material_lookup(doc_id) if material_lookup and doc_id else None
        pages = meta.get("page_count") or (page_count if single else None) or (lookup[0] if lookup else None)
        texts = (page_texts if single else None) or (lookup[1] if lookup else None)
        kept = []
        for where, raw in group["rows"]:
            problem = None
            if pages:
                try:
                    qs5.validate_source_page([raw], int(pages))
                except ValueError as exc:
                    problem = _strip_line(str(exc))
            if problem is None and texts:
                try:
                    qs5.validate_source_excerpt([raw], texts)
                except ValueError as exc:
                    problem = _strip_line(str(exc))
            if problem is not None:
                issue = DataIssue(problem, where, raw.get("id"))
                issues.append(issue)
                group["skipped"].append(issue.to_dict())
                continue
            kept.append(Question.model_validate(raw))
        if not kept and not group["skipped"]:
            continue
        level = meta.get("difficulty_level", meta.get("level"))
        if level is not None and (type(level) is not int or not 1 <= level <= 10):
            issues.append(DataIssue(f"difficulty_level은 1~10 사이의 정수여야 합니다: {level!r}"))
            level = None
        name = meta.get("file_name") or (file_name if single else None) or ""
        doc_title = meta.get("title") or (title if single else None) or (Path(name).stem if name else "") or f"학습 자료 {index}"
        sets.append(
            QuestionSet(
                document_id=doc_id or f"document-{index}",
                title=str(doc_title),
                file_name=str(name),
                page_count=int(pages or max((q.source_page for q in kept), default=0)),
                difficulty_level=level,
                questions=kept,
                skipped=group["skipped"],
            )
        )

    if issues and not skip_invalid:
        raise QuestionDataError(issues)
    sets = [s for s in sets if s.questions]
    if not sets:
        raise QuestionDataError(issues or [DataIssue("쓸 수 있는 문제가 없습니다.")])
    return sets


def load_question_set(data: str | bytes | list | dict, **kwargs) -> QuestionSet:
    """자료 하나짜리 입력을 읽는다. 자료가 여러 개면 QuestionDataError."""
    sets = load_question_sets(data, **kwargs)
    if len(sets) != 1:
        raise QuestionDataError([DataIssue(f"자료가 {len(sets)}개 들어 있습니다. load_question_sets()를 쓰세요.")])
    return sets[0]


def load_question_file(path: str | Path, **kwargs) -> list[QuestionSet]:
    path = Path(path)
    kwargs.setdefault("file_name", None)
    return load_question_sets(path.read_bytes(), **kwargs)


def _check_one(raw: object) -> str | None:
    """QS-5의 문제 단위 검사를 그대로 실행한다. 통과하면 None, 아니면 사유."""
    if not isinstance(raw, dict):
        return "JSON 객체여야 합니다."
    try:
        qs5.validate_required_fields(raw)
        qs5.validate_field_types(raw)
        qs5.validate_non_empty_strings(raw)
        qs5.validate_difficulty(raw)
        qs5.validate_answer_index(raw)
    except ValueError as exc:
        return str(exc)
    concept = raw.get("concept")
    if concept is not None and not isinstance(concept, str):
        return "자료형 오류: concept는 str이어야 합니다."
    return None
