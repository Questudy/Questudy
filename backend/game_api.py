"""제출용 화면이 쓰는 지도·플레이 API.

흐름: PDF 업로드(`/api/materials`) → 지도 생성 작업 시작(`POST /api/maps/generate`) → 작업 상태 조회
→ 지도 화면(`GET /api/maps/{id}`) → 행동(`POST /api/maps/{id}/actions`) → 결과(`GET /api/maps/{id}/result`).

판정(정답·피해·입장 허용·진행도·보상)은 모두 `engine.game`이 하고, 여기서는 저장과 연결만 한다.
문제 생성은 `backend.question_generator`(QS-6)의 범위 산정·문제 생성 함수를 그대로 부른다.

저장 위치: `.local/maps/<지도ID>/` (map.json 지도, state.json 진행 상태, meta.json 목록 표시 정보,
questions.jsonl 생성 문제). 행동마다 state.json을 통째로 다시 써서 '마지막 완료 턴'을 남긴다.
"""

from __future__ import annotations

import json
import logging
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Annotated, Callable, Literal
from uuid import UUID

from fastapi import APIRouter, Body, HTTPException
from pydantic import BaseModel, Field, StringConstraints, ValidationError

from backend.materials import CombinedMaterial, MaterialFile, load_material
from engine.game import (
    GameMap,
    GameRuleError,
    PlayState,
    apply_action,
    build_result,
    build_snapshot,
    build_wrong_note,
    new_play_state,
)
from engine.game.mapgen import MapGenerationError, generate_map
from engine.questions import QuestionDataError, load_question_sets, questions_to_jsonl
from engine.samples import sample_page_texts, sample_question_set

router = APIRouter(prefix="/api/maps", tags=["지도"])

# 생성 실패 원인을 백엔드 터미널에 남긴다. 자료 원문·프롬프트·LLM 응답은 남기지 않고 단계·예외 종류·메시지만 쓴다.
log = logging.getLogger("questudy.generate")
if not log.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(asctime)s [지도 생성] %(message)s", "%H:%M:%S"))
    log.addHandler(_handler)
    log.setLevel(logging.INFO)
    log.propagate = False
MAPS_DIR = Path(__file__).resolve().parents[1] / ".local" / "maps"
JOBS_DIR = Path(__file__).resolve().parents[1] / ".local" / "jobs"

Difficulty = Literal["easy", "normal", "hard"]
DIFFICULTY: dict[str, tuple[str, int]] = {
    # 화면 표시(Figma 03-2: 쉬움·보통·어려움) → (QS-6 문제 난이도, 엔진 지도 난이도 1~10)
    # 지도 난이도는 상·중·하 3단계(팀 결정). 화면 이름은 Figma 03-2를 따른다.
    "easy": ("하", 1),
    "normal": ("중", 2),
    "hard": ("상", 3),
}
IDLE_LIMIT = 120.0
"""플레이 시간을 셀 때 행동 하나 사이에 인정하는 최대 간격(초). 나가 있던 시간은 세지 않는다."""
QUESTIONS_PER_NODE = 2.5
"""엔진 기준 노드당 평균 몬스터 수 (GameConfig.target_enemies_per_node)."""
MAX_QUESTIONS = 30
"""자료 하나의 전투 노드 상한(12) × 평균 몬스터 수. 이보다 많이 만들면 여분 문제가 된다."""

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, {"code": code, "message": message})


# --------------------------------------------------------------------------- 저장
class MapMeta(BaseModel):
    map_id: str
    title: str
    file_name: str = ""
    page_count: int = 0
    files: list[MaterialFile] = Field(default_factory=list)
    material_id: str | None = None
    difficulty: Difficulty
    favorite: bool = False
    play_seconds: float = 0.0
    """플레이한 시간(초). 행동 사이 간격을 더하되, 오래 쉰 간격은 IDLE_LIMIT까지만 센다."""
    created_at: float
    updated_at: float


class MapStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.lock = threading.RLock()

    def _dir(self, map_id: str) -> Path:
        # 경로 조작 방지: 생성한 ID 모양(영문·숫자·하이픈)만 받는다
        if not map_id or not all(c.isalnum() or c == "-" for c in map_id):
            raise _error(404, "map_not_found", "지도를 찾을 수 없어요.")
        return self.root / map_id

    @staticmethod
    def _write(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)  # 쓰는 도중 꺼져도 이전 파일이 남도록

    def add(self, game_map: GameMap, meta: MapMeta, questions_jsonl: str) -> PlayState:
        with self.lock:
            folder = self._dir(game_map.id)
            state = new_play_state(game_map)
            self._write(folder / "questions.jsonl", questions_jsonl)
            self._write(folder / "map.json", game_map.model_dump_json())
            self._write(folder / "state.json", state.model_dump_json())
            self._write(folder / "meta.json", meta.model_dump_json())
            return state

    def meta(self, map_id: str) -> MapMeta:
        try:
            return MapMeta.model_validate_json((self._dir(map_id) / "meta.json").read_bytes())
        except (OSError, ValueError):
            raise _error(404, "map_not_found", "지도를 찾을 수 없어요.") from None

    def load(self, map_id: str) -> tuple[GameMap, PlayState, MapMeta]:
        meta = self.meta(map_id)
        folder = self._dir(map_id)
        try:
            game_map = GameMap.model_validate_json((folder / "map.json").read_bytes())
            state = PlayState.model_validate_json((folder / "state.json").read_bytes())
        except (OSError, ValueError):
            raise _error(500, "storage_failed", "저장된 지도를 읽지 못했어요.") from None
        return game_map, state, meta

    def save_state(self, state: PlayState, meta: MapMeta) -> None:
        folder = self._dir(state.map_id)
        self._write(folder / "state.json", state.model_dump_json())
        meta.updated_at = time.time()
        self._write(folder / "meta.json", meta.model_dump_json())

    def save_meta(self, meta: MapMeta) -> None:
        self._write(self._dir(meta.map_id) / "meta.json", meta.model_dump_json())

    def delete(self, map_id: str) -> None:
        folder = self._dir(map_id)
        self.meta(map_id)  # 없으면 404
        shutil.rmtree(folder)

    def all(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return [p.name for p in self.root.iterdir() if (p / "meta.json").is_file()]


store = MapStore(MAPS_DIR)


def _summary(game_map: GameMap, state: PlayState, meta: MapMeta) -> dict:
    battles = game_map.battle_ids
    done = len(set(battles) & set(state.completed))
    return {
        "mapId": meta.map_id,
        "title": meta.title,
        "fileName": meta.file_name,
        "pageCount": meta.page_count,
        "files": [f.model_dump() for f in meta.files],
        "difficulty": meta.difficulty,
        "favorite": meta.favorite,
        "status": state.status.value,
        "progress": {"completed": done, "total": len(battles), "percent": round(done / len(battles) * 100) if battles else 0},
        "player": {"hp": state.hp, "maxHp": state.max_hp},
        "createdAt": meta.created_at,
        "updatedAt": meta.updated_at,
        "playSeconds": round(meta.play_seconds),
    }


def _map_id() -> str:
    return f"map-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"


def _build_and_store(question_data: dict, title: str, difficulty: Difficulty, *, file_name: str,
                     page_count: int, material_id: str | None,
                     files: list[MaterialFile] | None = None, page_texts: dict[int, str] | None = None) -> str:
    """검증한 문제로 지도를 만들어 저장하고 지도 ID를 돌려준다."""
    sets = load_question_sets(question_data, page_count=page_count or None, page_texts=page_texts)
    game_map = generate_map(sets, difficulty=DIFFICULTY[difficulty][1], map_id=_map_id(), title=title)
    now = time.time()
    meta = MapMeta(map_id=game_map.id, title=title, file_name=file_name, page_count=page_count,
                   material_id=material_id, files=files or [], difficulty=difficulty, created_at=now, updated_at=now)
    questions = [q for s in sets for q in s.questions]
    store.add(game_map, meta, questions_to_jsonl(questions))
    return game_map.id


# --------------------------------------------------------------------------- 생성 작업
class Job(BaseModel):
    job_id: str
    status: Literal["running", "done", "failed"] = "running"
    stage: Literal["reading", "scope", "questions", "map", "done"] = "reading"
    map_id: str | None = None
    error: dict | None = None
    node_count: int | None = None
    question_count: int | None = None
    """만들 문제 수 (목표)."""
    questions_done: int = 0
    """지금까지 검사를 통과한 문제 수. 묶음이 끝날 때마다 늘어난다."""
    title: str = ""
    updated_at: float = 0.0


_jobs: dict[str, Job] = {}
_jobs_lock = threading.Lock()


def _save_job(job: Job) -> None:
    job.updated_at = time.time()
    try:
        MapStore._write(JOBS_DIR / f"{job.job_id}.json", job.model_dump_json())
    except OSError:
        log.warning("작업 상태 저장 실패 job=%s", job.job_id[:8])


def _load_job(job_id: str) -> Job | None:
    """메모리에 없으면 저장된 작업을 읽는다. 서버가 꺼지기 전에 진행 중이던 작업은 '중단됨'으로 바꾼다."""
    if not job_id.isalnum():
        return None
    try:
        job = Job.model_validate_json((JOBS_DIR / f"{job_id}.json").read_bytes())
    except (OSError, ValueError):
        return None
    if job.status == "running":
        job.status = "failed"
        job.error = {"code": "interrupted", "stage": job.stage,
                     "message": "서버가 다시 켜지면서 지도 만들기가 멈췄어요. 다시 시도해 주세요."}
        _save_job(job)
    return job


def _llm_caller() -> Callable[[str], str]:
    """ChatGPT 로그인 세션(QS-6 question_api)의 토큰으로 LLM을 부르는 함수. 로그인 안 했으면 401."""
    from backend import question_api
    from backend.llm_client import call_llm

    with question_api.session_lock:
        session = question_api.session
        if not question_api.ensure_session():  # 만료됐으면 저장된 리프레시 토큰으로 갱신한다
            raise _error(401, "auth_required", "문제를 만들려면 ChatGPT 로그인이 필요해요.")
        token, model = session["access_token"], question_api.preferred_model()
    return lambda prompt: call_llm(prompt, token, model)


def _run_generation(job: Job, material_id: UUID, title: str, difficulty: Difficulty, file_name: str,
                    page_count: int, page_texts: dict[int, str], llm: Callable[[str], str], files: list[MaterialFile]) -> None:
    from backend.generation import GenerationError, estimate, generate

    def update(**fields) -> None:
        with _jobs_lock:
            for k, v in fields.items():
                setattr(job, k, v)
            _save_job(job)

    level = DIFFICULTY[difficulty][0]
    started = time.perf_counter()
    log.info("시작 job=%s 쪽수=%d 글자 있는 쪽=%d 난이도=%s", job.job_id[:8], page_count, len(page_texts), level)
    try:
        update(stage="scope")
        scope = estimate(str(material_id), page_texts, level, llm)
        log.info("범위 산정 job=%s 생성 가능=%s 노드=%s (%.0f초)", job.job_id[:8], scope["can_generate"],
                 scope["recommended_node_count"], time.perf_counter() - started)
        if not scope["can_generate"]:
            update(status="failed", error={"code": "insufficient_material", "message": scope["reason"]})
            return
        # 엔진은 노드당 몬스터 2~3마리로 지도를 만든다. LLM이 산정한 노드 수에 맞춰 문제 수를 정한다.
        count = max(2, min(MAX_QUESTIONS, round(scope["recommended_node_count"] * QUESTIONS_PER_NODE)))
        update(stage="questions", node_count=scope["recommended_node_count"], question_count=count)
        questions = generate(str(material_id), page_count, page_texts, count, level, llm,
                             on_progress=lambda done: update(questions_done=min(done, count)))
        update(stage="map", questions_done=len(questions))
        data = {"document_id": str(material_id), "title": title, "file_name": file_name,
                "page_count": page_count, "questions": questions}
        map_id = _build_and_store(data, title, difficulty, file_name=file_name, page_count=page_count,
                                  material_id=str(material_id), page_texts=page_texts, files=files)
        update(status="done", stage="done", map_id=map_id)
        log.info("완료 job=%s 지도=%s 문제=%d/%d (%.0f초)", job.job_id[:8], map_id, len(questions), count,
                 time.perf_counter() - started)
    except GenerationError as exc:
        log.warning("실패 job=%s 단계=%s %s", job.job_id[:8], job.stage, exc.detail)
        update(status="failed", error={"code": exc.code, "stage": job.stage, "detail": exc.detail[:300], "message": exc.message})
    except (QuestionDataError, MapGenerationError, ValueError) as exc:
        detail = _brief(exc)
        log.warning("실패 job=%s 단계=%s 검사 오류 %s", job.job_id[:8], job.stage, detail)
        update(status="failed", error={"code": "invalid_questions", "stage": job.stage, "detail": detail,
                                       "message": "AI가 만든 결과가 검사를 통과하지 못했어요. 다시 시도해 주세요."})
    except Exception as exc:  # noqa: BLE001 - LLM 통신 실패 등
        detail = _brief(exc)
        log.warning("실패 job=%s 단계=%s %s", job.job_id[:8], job.stage, detail)
        update(status="failed", error={"code": "generation_failed", "stage": job.stage, "detail": detail,
                                       "message": "지도를 만들지 못했어요. 잠시 뒤 다시 시도해 주세요."})


def _brief(exc: Exception) -> str:
    """예외 종류와 메시지(최대 300자). 원인 예외가 있으면 함께 적는다."""
    text = f"{type(exc).__name__}: {exc}"
    if exc.__cause__ is not None:
        text += f" (원인: {type(exc.__cause__).__name__}: {exc.__cause__})"
    return text[:300]


class GenerateRequest(BaseModel):
    material_id: UUID
    title: Title
    difficulty: Difficulty
    file_name: str = Field(default="", max_length=255)


@router.post("/generate", status_code=202, summary="PDF 자료로 지도 만들기 시작 (범위 산정 1회 + 묶음별 문제 생성)")
def start_generation(body: GenerateRequest) -> dict:
    _, material = load_material(body.material_id)
    page_texts = {p.page_number: p.text for p in material.pages if p.text_status == "extracted" and p.text.strip()}
    if not page_texts:
        raise _error(422, "no_text", "PDF에서 글자를 찾지 못했어요. 글자를 선택할 수 있는 PDF를 올려 주세요.")
    llm = _llm_caller()
    job = Job(job_id=uuid.uuid4().hex, title=body.title)
    with _jobs_lock:
        _jobs[job.job_id] = job
        _save_job(job)
    threading.Thread(
        target=_run_generation,
        args=(job, body.material_id, body.title, body.difficulty, body.file_name, material.page_count, page_texts, llm,
              material.files if isinstance(material, CombinedMaterial) else []),
        daemon=True,
    ).start()
    return job.model_dump()


@router.get("/jobs/{job_id}", summary="지도 만들기 진행 상태")
def generation_status(job_id: str) -> dict:
    with _jobs_lock:
        job = _jobs.get(job_id) or _load_job(job_id)
        if job is None:
            raise _error(404, "job_not_found", "진행 중인 지도 만들기를 찾을 수 없어요.")
        return job.model_dump()


class SampleRequest(BaseModel):
    title: Title = "운영체제 샘플"
    difficulty: Difficulty = "normal"


@router.post("/sample", status_code=201, summary="샘플 문제(운영체제 24문제)로 지도 만들기 (LLM 없이 확인용)")
def create_sample(body: Annotated[SampleRequest | None, Body()] = None) -> dict:
    body = body or SampleRequest()
    sample = sample_question_set()
    data = {"document_id": sample.document_id, "title": sample.title, "file_name": sample.file_name,
            "page_count": sample.page_count,
            "questions": [json.loads(q.to_jsonl_line()) for q in sample.questions]}
    with store.lock:
        map_id = _build_and_store(
            data, body.title, body.difficulty, file_name=sample.file_name, page_count=sample.page_count,
            material_id=None, page_texts=sample_page_texts(),
        )
    return {"mapId": map_id}


# --------------------------------------------------------------------------- 목록·관리
@router.get("", summary="내 지도 목록 (최근 플레이 순)")
def list_maps() -> list[dict]:
    rows = []
    with store.lock:
        for map_id in store.all():
            try:
                rows.append(_summary(*store.load(map_id)))
            except HTTPException:
                continue  # 읽을 수 없는 지도는 목록에서 뺀다 (파일은 지우지 않는다)
    return sorted(rows, key=lambda r: r["updatedAt"], reverse=True)


class MapPatch(BaseModel):
    title: str | None = None
    favorite: bool | None = None


@router.patch("/{map_id}", summary="지도 이름 바꾸기·즐겨찾기")
def update_map(map_id: str, body: MapPatch) -> dict:
    with store.lock:
        game_map, state, meta = store.load(map_id)
        if body.title is not None:
            title = body.title.strip()
            if not title:
                raise _error(422, "title_required", "지도 이름을 입력해 주세요.")
            if len(title) > 40:
                raise _error(422, "title_too_long", "지도 이름은 40자 이하로 입력해 주세요.")
            meta.title = title
        if body.favorite is not None:
            meta.favorite = body.favorite
        store.save_meta(meta)
        return _summary(game_map, state, meta)


@router.delete("/{map_id}", status_code=204, summary="지도 삭제")
def delete_map(map_id: str) -> None:
    """지도와 진행 기록을 지운다. 그 지도를 만든 PDF는 다른 지도가 쓰지 않을 때만 함께 지운다."""
    with store.lock:
        material_id = store.meta(map_id).material_id
        store.delete(map_id)
        if material_id and not any(_uses(other, material_id) for other in store.all()):
            _delete_material(material_id)


def _uses(map_id: str, material_id: str) -> bool:
    try:
        return store.meta(map_id).material_id == material_id
    except HTTPException:
        return False


def _delete_material(material_id: str) -> None:
    from backend import materials

    try:
        folder = materials.MATERIALS_DIR / str(UUID(material_id))
    except ValueError:
        return
    shutil.rmtree(folder, ignore_errors=True)


# --------------------------------------------------------------------------- 플레이
def _snapshot(game_map: GameMap, state: PlayState, meta: MapMeta) -> dict:
    snapshot = build_snapshot(game_map, state)
    snapshot["title"] = meta.title
    snapshot["meta"] = _summary(game_map, state, meta)
    return snapshot


@router.get("/{map_id}", tags=["플레이"], summary="지도 화면 상태 (snapshot)")
def get_map(map_id: str) -> dict:
    with store.lock:
        return _snapshot(*store.load(map_id))


@router.post("/{map_id}/actions", tags=["플레이"], summary="행동 하나 처리 (이동·대상 선택·답안·아이템·보상·종료)")
def act(map_id: str, action: Annotated[dict, Body(examples=[
    {"type": "move", "node_id": "a1-1"},
    {"type": "select_target", "enemy_slot": 1},
    {"type": "answer", "choice_index": 2},
    {"type": "use_item", "item": "pass"},
    {"type": "claim_reward", "option_index": 0},
    {"type": "end_exploration"},
])]) -> dict:
    with store.lock:
        game_map, state, meta = store.load(map_id)
        try:
            result = apply_action(game_map, state, action)
        except GameRuleError as exc:
            raise HTTPException(409, exc.to_dict()) from None
        except ValidationError as exc:
            raise HTTPException(422, {"code": "invalid_action", "message": "행동 형식이 올바르지 않아요.",
                                      "errors": json.loads(exc.json())}) from None
        try:
            meta.play_seconds += min(max(0.0, time.time() - meta.updated_at), IDLE_LIMIT)
            store.save_state(result.state, meta)
        except OSError:
            raise _error(500, "storage_failed", "진행 상태를 저장하지 못했어요. 다시 시도해 주세요.") from None
        return {"snapshot": _snapshot(game_map, result.state, meta), "events": result.events}


@router.get("/{map_id}/result", tags=["플레이"], summary="탐험 결과 (진행 중에도 조회 가능)")
def result(map_id: str) -> dict:
    with store.lock:
        game_map, state, meta = store.load(map_id)
    data = build_result(game_map, state)
    data["title"] = meta.title
    data["meta"] = _summary(game_map, state, meta)
    return data


@router.get("/{map_id}/wrong-note", tags=["플레이"], summary="오답 노트 (클리어한 노드)")
def wrong_note(map_id: str, node_id: str | None = None) -> dict:
    with store.lock:
        game_map, state, _ = store.load(map_id)
    try:
        return build_wrong_note(game_map, state, node_id)
    except GameRuleError as exc:
        raise HTTPException(409, exc.to_dict()) from None
