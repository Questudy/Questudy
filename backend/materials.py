import logging
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from typing import BinaryIO, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from pypdf import PdfReader
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser


router = APIRouter(prefix="/api/materials", tags=["학습 자료"])
MATERIALS_DIR = Path(__file__).resolve().parents[1] / ".local" / "materials"
MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 100

# 파서 경고에는 업로드한 문서의 문자열이나 바이트가 포함될 수 있다.
pdf_logger = logging.getLogger("pypdf")
pdf_logger.addHandler(logging.NullHandler())
pdf_logger.propagate = False


class PageText(BaseModel):
    page_number: int
    text: str
    text_status: Literal["extracted", "no_text", "extraction_failed"]


class Material(BaseModel):
    material_id: UUID
    page_count: int
    pages: list[PageText]


class ErrorResponse(BaseModel):
    code: str
    message: str


class MaterialError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


async def material_error_response(request: Request, exc: MaterialError) -> JSONResponse:
    return JSONResponse({"code": exc.code, "message": str(exc)}, status_code=exc.status)


class SingleFileParser(MultiPartParser):
    """파일이 임시 디스크로 넘어가기 전에도 수신한 파일 바이트를 제한한다."""

    received = 0

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        self.received += end - start
        if self.received > MAX_BYTES:
            raise MaterialError(413, "limit_exceeded", "파일 용량은 10 MiB 이하여야 합니다.")
        super().on_part_data(data, start, end)


def extract_pages(source: BinaryIO) -> list[PageText]:
    try:
        reader = PdfReader(source)
        if reader.is_encrypted:
            raise MaterialError(422, "unreadable_pdf", "PDF의 암호 보호를 해제한 뒤 다시 올려 주세요.")
        count = len(reader.pages)
        if count > MAX_PAGES:
            raise MaterialError(413, "limit_exceeded", "PDF는 100쪽 이하여야 합니다.")
        if not count:
            raise MaterialError(422, "unreadable_pdf", "PDF에 읽을 수 있는 페이지가 없습니다.")
        pages = []
        for number, page in enumerate(reader.pages, 1):
            try:
                text = page.extract_text()
                status = "extracted" if text.strip() else "no_text"
                result = PageText(page_number=number, text=text if text.strip() else "", text_status=status)
            except OSError:
                raise
            except Exception:
                # 폰트나 내용 스트림 하나가 손상돼도 나머지 페이지와 원본을 보존한다.
                result = PageText(page_number=number, text="", text_status="extraction_failed")
            pages.append(result)
        return pages
    except (MaterialError, OSError):
        raise
    except Exception as exc:
        raise MaterialError(422, "unreadable_pdf", "PDF 페이지를 열 수 없습니다. 원본을 확인해 주세요.") from exc


def store_material(upload: UploadFile) -> Material:
    source = upload.file
    if not (upload.filename or "").lower().endswith(".pdf") or source.read(5) != b"%PDF-":
        raise MaterialError(415, "unsupported_format", "PDF 형식의 파일을 선택해 주세요.")
    source.seek(0)
    pages = extract_pages(source)
    material = Material(material_id=uuid4(), page_count=len(pages), pages=pages)
    MATERIALS_DIR.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=MATERIALS_DIR) as staging:
        directory = Path(staging)
        source.seek(0)
        with (directory / "source.pdf").open("wb") as target:
            copyfileobj(source, target)
        (directory / "pages.json").write_text(material.model_dump_json(), encoding="utf-8")
        directory.rename(MATERIALS_DIR / str(material.material_id))
    return material


def load_material(material_id: UUID) -> tuple[Path, Material]:
    directory = MATERIALS_DIR / str(material_id)
    if not directory.is_dir():
        raise MaterialError(404, "material_not_found", "자료를 찾을 수 없습니다.")
    source = directory / "source.pdf"
    if not source.is_file():
        raise MaterialError(500, "storage_failed", "보관된 PDF를 읽을 수 없습니다.")
    try:
        material = Material.model_validate_json((directory / "pages.json").read_bytes())
    except (OSError, ValueError) as exc:
        raise MaterialError(500, "storage_failed", "보관된 페이지 정보를 읽을 수 없습니다.") from exc
    return source, material


@router.post(
    "", summary="PDF 한 개 업로드", status_code=201,
    responses={status: {"model": ErrorResponse} for status in (413, 415, 422, 500)},
    openapi_extra={"requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
        "type": "object", "required": ["file"],
        "properties": {"file": {"type": "string", "format": "binary", "description": "PDF 한 개 (10 MiB, 100쪽 이하)"}},
    }}}}},
)
async def upload_material(request: Request) -> Material:
    count_error = MaterialError(422, "invalid_file_count", "file 필드에 PDF 한 개를 올려 주세요.")
    if request.headers.get("content-type", "").partition(";")[0].lower() != "multipart/form-data":
        raise count_error
    parser = SingleFileParser(request.headers, request.stream(), max_files=1, max_fields=0)
    try:
        form = await parser.parse()
        try:
            upload = form.get("file")
            if not isinstance(upload, UploadFile):
                raise count_error
            return await run_in_threadpool(store_material, upload)
        finally:
            await form.close()
    except MultiPartException as exc:
        raise count_error from exc
    except OSError as exc:
        raise MaterialError(500, "storage_failed", "자료를 저장하지 못했습니다. 다시 시도해 주세요.") from exc


@router.get(
    "/{material_id}/source", summary="보관된 원본 PDF 열기", response_class=FileResponse,
    responses={200: {"content": {"application/pdf": {}}}, 404: {"model": ErrorResponse},
               500: {"model": ErrorResponse}},
)
def original_pdf(material_id: UUID) -> FileResponse:
    source, _ = load_material(material_id)
    return FileResponse(source, media_type="application/pdf")
