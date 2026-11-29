"""엔진 확인용 개발 서버 (기본 http://127.0.0.1:8001).

`backend/`(포트 8000)와 별개로 게임 엔진만 브라우저에서 돌려 보는 도구다. 제출용 API·화면이 아니며,
엔드포인트 이름과 저장 방식은 백엔드 담당이 실제 API를 만들 때 참고용으로만 쓴다.

    uv run --locked python -m engine serve          # 또는 루트의 dev-engine.bat

- `/`        : 엔진 확인 페이지 (AI 결과 JSON 올리기·난이도 1~10 고르기 → 지도 → 전투·보상·복기·오답 노트·결과)
              PDF 올리기: QS-4(backend.materials)와 같은 코드로 PDF를 저장·추출하고, AI 대신 원문으로 만든
              테스트용 빈칸 문제(engine/testgen.py)로 지도를 만들어 볼 수 있다.
- `/docs`    : 엔진 API Swagger UI
- 저장 위치 : .local/engine/server/<지도ID>/ (map.json, state.json, questions.jsonl) — 다시 켜도 이어 하기

문제는 AI 담당이 만든 JSON(QS-5 형식)을 그대로 받는다. 문제의 document_id가 QS-4로 올린 자료의
material_id와 같으면 `backend.materials.load_material()`로 쪽수·쪽별 텍스트를 읽어 쪽번호·발췌도 검사한다.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from importlib import resources
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response
from pydantic import BaseModel, ValidationError

from backend import materials  # QS-4 PDF 업로드·추출을 그대로 쓴다

from .game import (
    GameMap,
    GameRuleError,
    PlayState,
    apply_action,
    build_result,
    build_snapshot,
    build_wrong_note,
    new_play_state,
)
from .game.content import ENEMY_KINDS, ITEM_NAMES
from .game.mapgen import MapGenerationError, generate_map
from .game.models import MAX_DIFFICULTY, MIN_DIFFICULTY
from .game.simulate import synthetic_source
from .questions import QuestionDataError, load_question_sets, questions_to_jsonl
from .samples import sample_jsonl, sample_question_set
from .testgen import NotEnoughTextError, make_test_questions

DEFAULT_ROOT = Path(".local") / "engine" / "server"


def backend_material(document_id: str) -> tuple[int, dict[int, str]] | None:
    """QS-4로 올린 자료면 (쪽수, {쪽번호: 텍스트}). 아니면 None."""
    try:
        material_id = UUID(document_id)
    except (ValueError, TypeError):
        return None
    try:
        from backend.materials import load_material

        _, material = load_material(material_id)
    except Exception:  # noqa: BLE001 - 자료가 없거나 읽을 수 없으면 쪽 검사 없이 진행
        return None
    return material.page_count, {p.page_number: p.text for p in material.pages}


class DevStore:
    """지도와 진행 상태를 메모리에 두고 .local 아래 JSON으로도 저장한다."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.lock = threading.RLock()
        self.maps: dict[str, GameMap] = {}
        self.states: dict[str, PlayState] = {}
        self.updated: dict[str, float] = {}
        self._load()

    def _load(self) -> None:
        if not self.root.exists():
            return
        for folder in sorted(self.root.iterdir()):
            map_file, state_file = folder / "map.json", folder / "state.json"
            if not map_file.exists():
                continue
            try:
                game_map = GameMap.model_validate_json(map_file.read_text(encoding="utf-8"))
                state = (
                    PlayState.model_validate_json(state_file.read_text(encoding="utf-8"))
                    if state_file.exists()
                    else new_play_state(game_map)
                )
            except (ValueError, ValidationError):
                continue  # 형식이 바뀐 예전 파일은 건너뛴다
            self.maps[game_map.id] = game_map
            self.states[game_map.id] = state
            self.updated[game_map.id] = state_file.stat().st_mtime if state_file.exists() else map_file.stat().st_mtime

    def _write(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)  # 쓰는 도중 꺼져도 이전 파일이 남도록

    def add(self, game_map: GameMap, extra: dict[str, str] | None = None) -> PlayState:
        with self.lock:
            state = new_play_state(game_map)
            folder = self.root / game_map.id
            self._write(folder / "map.json", game_map.model_dump_json(indent=1))
            for name, text in (extra or {}).items():
                self._write(folder / name, text)
            self.maps[game_map.id] = game_map
            self.save_state(state)
            return state

    def save_state(self, state: PlayState) -> None:
        with self.lock:
            self._write(self.root / state.map_id / "state.json", state.model_dump_json(indent=1))
            self.states[state.map_id] = state
            self.updated[state.map_id] = time.time()

    def get(self, map_id: str) -> tuple[GameMap, PlayState]:
        with self.lock:
            if map_id not in self.maps:
                raise HTTPException(404, {"code": "map_not_found", "message": "지도를 찾을 수 없어요."})
            return self.maps[map_id], self.states[map_id]


class PdfMapItem(BaseModel):
    material_id: UUID
    title: str = ""
    """화면에 보일 자료 이름. PDF 여러 개를 합친 자료면 화면이 파일 이름을 이어 붙여 넘긴다 (예: 1장 + 2장)."""


class PdfMapRequest(BaseModel):
    materials: list[PdfMapItem]
    difficulty: int | None = None
    seed: int | None = None


class DemoRequest(BaseModel):
    difficulty: int | None = None
    """지도 난이도 1~10 (필수). 지도를 만들 때 사용자가 고른다."""
    synthetic: int | None = None
    """주면 가짜 문제 N개로 큰 지도를 만든다. 없으면 샘플 AI 결과(운영체제 6쪽, 24문제)를 쓴다."""
    seed: int | None = None


def _unique_id(prefix: str) -> str:
    return f"{prefix}-{time.strftime('%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}"


def create_app(root: Path | None = None) -> FastAPI:
    store = DevStore(root or DEFAULT_ROOT)
    app = FastAPI(
        title="Questudy Engine (개발 확인용)",
        version="0.3.0",
        description="AI가 만든 문제 JSON으로 게임 엔진을 브라우저에서 확인하는 개발 서버. 제출용 API가 아니다.",
    )

    # PDF 업로드(QS-4): /api/materials, /api/materials/batch, /api/materials/{id}/source 를 그대로 붙인다.
    # 저장 위치도 백엔드와 같은 .local/materials 라서 어느 서버로 올린 자료든 함께 쓸 수 있다.
    app.include_router(materials.router)
    app.add_exception_handler(materials.MaterialError, materials.material_error_response)

    def map_response(sets: list, game_map: GameMap) -> dict:
        all_questions = [q for s in sets for q in s.questions]
        state = store.add(game_map, extra={"questions.jsonl": questions_to_jsonl(all_questions)})
        return {
            "mapId": game_map.id,
            "snapshot": build_snapshot(game_map, state),
            "documents": [
                {
                    "documentId": s.document_id,
                    "title": s.title,
                    "counts": s.counts(),
                    "pageCheck": backend_material(s.document_id) is not None,
                    "skipped": s.skipped,
                }
                for s in sets
            ],
        }

    @app.get("/", include_in_schema=False)
    def page() -> HTMLResponse:
        html = resources.files(__package__).joinpath("devpage.html").read_text(encoding="utf-8")
        return HTMLResponse(html)

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon() -> Response:
        return Response(status_code=204)

    @app.get("/api/engine/status", tags=["상태"], summary="화면 표시용 이름·난이도 범위")
    def status() -> dict:
        return {
            "enemyNames": dict(ENEMY_KINDS),
            "itemNames": ITEM_NAMES,
            "difficulty": {"min": MIN_DIFFICULTY, "max": MAX_DIFFICULTY},
        }

    @app.get("/api/engine/sample-questions", tags=["지도"], summary="AI 결과 예시 JSONL (QS-5 형식, 24문제)")
    def sample_questions() -> PlainTextResponse:
        return PlainTextResponse(
            sample_jsonl(),
            media_type="application/x-ndjson; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="sample_questions.jsonl"'},
        )

    @app.get("/api/engine/maps", tags=["지도"], summary="저장된 지도 목록 (최근 순)")
    def list_maps() -> list[dict]:
        with store.lock:
            rows = []
            for map_id, game_map in store.maps.items():
                state = store.states[map_id]
                battles = game_map.battle_ids
                rows.append(
                    {
                        "mapId": map_id,
                        "title": game_map.title,
                        "difficulty": game_map.difficulty,
                        "status": state.status.value,
                        "completed": len(set(battles) & set(state.completed)),
                        "total": len(battles),
                        "updated": store.updated.get(map_id, 0),
                    }
                )
        return sorted(rows, key=lambda r: r["updated"], reverse=True)

    @app.post(
        "/api/engine/maps",
        tags=["지도"],
        summary="AI 결과 JSON으로 지도 만들기",
        description="본문에 AI가 만든 문제 데이터를 그대로 보낸다: JSONL 텍스트, JSON 배열, "
        "또는 {document_id, title, file_name, page_count, difficulty_level, questions} 객체. "
        "지도 난이도(1~10)는 difficulty 쿼리로 준다 (본문의 difficulty_level보다 우선). "
        "QS-5 규칙으로 검사하고, 하나라도 잘못되면 422와 문제별 사유(issues)를 돌려준다.",
        openapi_extra={"requestBody": {"required": True, "content": {
            "application/x-ndjson": {"schema": {"type": "string"}},
            "application/json": {"schema": {"type": "object"}},
        }}},
    )
    async def create_map(
        request: Request,
        difficulty: int | None = None,
        title: str | None = None,
        file_name: str | None = None,
        skip_invalid: bool = False,
        seed: int | None = None,
    ) -> dict:
        raw = await request.body()
        try:
            sets = load_question_sets(raw, title=title, file_name=file_name, material_lookup=backend_material, skip_invalid=skip_invalid)
            game_map = generate_map(sets, difficulty=difficulty, seed=seed, map_id=_unique_id("map"))
        except QuestionDataError as exc:
            raise HTTPException(422, exc.to_dict()) from None
        except MapGenerationError as exc:
            raise HTTPException(422, exc.to_dict()) from None
        return map_response(sets, game_map)

    @app.post(
        "/api/engine/maps/from-pdfs",
        tags=["지도"],
        summary="올린 PDF로 테스트 지도 만들기 (AI 아님)",
        description="POST /api/materials/batch로 올린 자료(PDF 여러 개를 합친 자료 하나)의 material_id를 받아, 원문 문장으로 만든 테스트용 빈칸 문제"
        "(engine/testgen.py)로 지도를 만든다. 문제는 AI 결과 JSON과 같은 QS-5 검사·쪽번호·발췌 검사를 거친다. "
        "AI 문제 생성(QS-6)이 연결되기 전 흐름 확인용이며 문제 품질은 보장하지 않는다.",
    )
    def create_map_from_pdfs(body: PdfMapRequest) -> dict:
        if not body.materials:
            raise HTTPException(422, {"code": "no_materials", "message": "먼저 PDF를 올려 주세요."})
        documents = []
        for n, item in enumerate(body.materials, start=1):
            _, material = materials.load_material(item.material_id)  # 없으면 404 material_not_found
            title = item.title.removesuffix(".pdf").removesuffix(".PDF").strip() or f"자료 {n}"
            pages = {p.page_number: p.text for p in material.pages}
            try:
                questions = make_test_questions(str(item.material_id), pages, title=title, seed=body.seed or 0)
            except NotEnoughTextError as exc:
                raise HTTPException(422, exc.to_dict()) from None
            documents.append({
                "document_id": str(item.material_id), "title": title, "file_name": item.title,
                "page_count": material.page_count, "questions": questions,
            })
        try:
            sets = load_question_sets({"documents": documents}, material_lookup=backend_material)
            names = ", ".join(s.title for s in sets)
            game_map = generate_map(
                sets, difficulty=body.difficulty, seed=body.seed, map_id=_unique_id("pdf"), title=f"[테스트 문제] {names}",
            )
        except (QuestionDataError, MapGenerationError) as exc:
            raise HTTPException(422, exc.to_dict()) from None
        return map_response(sets, game_map)

    @app.post("/api/engine/maps/demo", tags=["지도"], summary="샘플 AI 결과로 데모 지도 만들기")
    def create_demo(body: Annotated[DemoRequest | None, Body()] = None) -> dict:
        body = body or DemoRequest()
        try:
            if body.synthetic:
                if not 2 <= body.synthetic <= 300:
                    raise HTTPException(422, {"code": "invalid_size", "message": "문제 수는 2~300이어야 해요."})
                game_map = generate_map(
                    [synthetic_source(body.synthetic)], difficulty=body.difficulty, seed=body.seed,
                    map_id=_unique_id("test"), title=f"테스트 지도 (가짜 문제 {body.synthetic}개)",
                )
            else:
                game_map = generate_map(
                    [sample_question_set()], difficulty=body.difficulty, seed=body.seed, map_id=_unique_id("sample"),
                )
        except MapGenerationError as exc:
            raise HTTPException(422, exc.to_dict()) from None
        state = store.add(game_map)
        return {"mapId": game_map.id, "snapshot": build_snapshot(game_map, state)}

    @app.get("/api/engine/maps/{map_id}", tags=["플레이"], summary="현재 화면 상태 (snapshot)")
    def get_map(map_id: str) -> dict:
        game_map, state = store.get(map_id)
        return build_snapshot(game_map, state)

    @app.post("/api/engine/maps/{map_id}/actions", tags=["플레이"], summary="행동 하나 처리")
    def act(
        map_id: str,
        action: Annotated[dict, Body(examples=[
            {"type": "move", "node_id": "a1-1"},
            {"type": "answer", "choice_index": 2},
            {"type": "start_review", "node_id": "a1-1"},
            {"type": "end_review"},
        ])],
    ) -> dict:
        with store.lock:
            game_map, state = store.get(map_id)
            try:
                result = apply_action(game_map, state, action)
            except GameRuleError as exc:
                raise HTTPException(409, exc.to_dict()) from None
            except ValidationError as exc:
                raise HTTPException(422, {"code": "invalid_action", "message": "행동 형식이 올바르지 않아요.", "errors": json.loads(exc.json())}) from None
            store.save_state(result.state)
            return {"snapshot": build_snapshot(game_map, result.state), "events": result.events}

    @app.get(
        "/api/engine/maps/{map_id}/wrong-note",
        tags=["플레이"],
        summary="오답 노트 (클리어한 노드)",
        description="node_id를 주면 그 노드만, 생략하면 클리어한 모든 노드. 클리어하지 않은 노드는 409.",
    )
    def wrong_note(map_id: str, node_id: str | None = None) -> dict:
        game_map, state = store.get(map_id)
        try:
            return build_wrong_note(game_map, state, node_id)
        except GameRuleError as exc:
            raise HTTPException(409, exc.to_dict()) from None

    @app.get("/api/engine/maps/{map_id}/result", tags=["플레이"], summary="결과 (진행 중에도 조회 가능)")
    def result(map_id: str) -> dict:
        game_map, state = store.get(map_id)
        return build_result(game_map, state)

    @app.post("/api/engine/maps/{map_id}/restart", tags=["플레이"], summary="같은 지도를 처음부터 (개발용)")
    def restart(map_id: str) -> dict:
        with store.lock:
            game_map, _ = store.get(map_id)
            state = new_play_state(game_map)
            store.save_state(state)
            return build_snapshot(game_map, state)

    return app


def serve(host: str = "127.0.0.1", port: int = 8001, open_browser: bool = True) -> None:
    import webbrowser

    import uvicorn

    class LocalServer(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            if not self.started:
                return
            url = f"http://{host}:{port}/"
            print(f"엔진 확인 페이지: {url}   (API 문서: {url}docs)", flush=True)
            if open_browser:
                try:
                    webbrowser.open(url)
                except (webbrowser.Error, OSError):
                    pass

    LocalServer(uvicorn.Config(create_app(), host=host, port=port)).run()
