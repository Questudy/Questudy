from pathlib import Path
from typing import Annotated

from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StringConstraints

from backend.materials import MaterialError, material_error_response, router as materials_router
from backend.game_api import router as game_router
from backend.question_api import router as question_router


app = FastAPI(
    title="Questudy Backend",
    version="0.1.0",
)
app.include_router(materials_router)
app.include_router(question_router)
app.include_router(game_router)
app.add_exception_handler(MaterialError, material_error_response)

# 빌드한 화면(frontend/dist)이 있으면 같은 주소에서 함께 연다. start-questudy.bat이 빌드한 뒤 서버를 켠다.
FRONTEND_DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"


class SampleRequest(BaseModel):
    message: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=200, strict=True),
    ] = Field(description="앞뒤 공백을 제외한 1~200자 문자열", examples=["안녕하세요"])


class SampleResponse(BaseModel):
    message: str


@app.get("/", include_in_schema=False)
def index() -> Response:
    page = FRONTEND_DIST / "index.html"
    if page.is_file():
        return FileResponse(page)
    return RedirectResponse(url="/docs")


@app.get("/api/health", tags=["상태"], summary="서버 상태 확인")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/sample", tags=["샘플"], summary="문자열 입력 검증", response_model=SampleResponse)
def sample(body: SampleRequest) -> SampleResponse:
    return SampleResponse(message=body.message)


if (FRONTEND_DIST / "index.html").is_file():
    # API·문서 경로가 먼저 등록되어 있으므로 나머지 경로(그림·스크립트)만 여기로 온다.
    app.mount("/", StaticFiles(directory=FRONTEND_DIST), name="frontend")
