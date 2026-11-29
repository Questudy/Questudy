import logging
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from typing import BinaryIO, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, TypeAdapter
from pypdf import PdfReader, PdfWriter
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser


router = APIRouter(prefix="/api/materials", tags=["학습 자료"])
MATERIALS_DIR = Path(__file__).resolve().parents[1] / ".local" / "materials"
MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 100
MAX_FILES = 5  # 여러 개 업로드(POST /api/materials/batch)의 요청당 PDF 수. 임시값 (쪽수·용량 한도는 파일마다)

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
    def __init__(self, status: int, code: str, message: str, **extra: object):
        super().__init__(message)
        self.status = status
        self.code = code
        self.extra = extra  # 여러 개 업로드에서 실패한 파일 위치(file_index, file_name)


async def material_error_response(request: Request, exc: MaterialError) -> JSONResponse:
    return JSONResponse({"code": exc.code, "message": str(exc), **exc.extra}, status_code=exc.status)


class SingleFileParser(MultiPartParser):
    """파일이 임시 디스크로 넘어가기 전에도 수신한 파일 바이트를 제한한다."""

    received = 0

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        self.received += end - start
        if self.received > MAX_BYTES:
            raise MaterialError(413, "limit_exceeded", "파일 용량은 10 MiB 이하여야 합니다.")
        super().on_part_data(data, start, end)


class MultiFileParser(MultiPartParser):
    """PDF 여러 개: 파일마다 수신 바이트를 따로 세어 한도를 넘으면 바로 멈춘다."""

    part_number = 0
    part_received = 0

    def on_part_begin(self) -> None:
        super().on_part_begin()
        self.part_number += 1
        self.part_received = 0

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        self.part_received += end - start
        if self.part_received > MAX_BYTES:
            name = self._current_part.file.filename if self._current_part.file else ""
            raise MaterialError(
                413, "limit_exceeded", f"{self.part_number}번째 파일({name}): 파일 용량은 10 MiB 이하여야 합니다.",
                file_index=self.part_number - 1, file_name=name,
            )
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


class MaterialFile(BaseModel):
    file_name: str
    first_page: int  # 합친 자료에서 이 파일이 시작하는 쪽번호
    page_count: int


class CombinedMaterial(Material):
    """PDF 여러 개를 한 자료로 합친 결과. 쪽번호는 파일 순서대로 이어진다 (두 번째 파일의 1쪽 = 첫 파일 쪽수 + 1)."""

    files: list[MaterialFile]


def store_combined_material(uploads: list[UploadFile]) -> CombinedMaterial:
    """PDF 여러 개를 올린 순서대로 이어 붙여 자료 하나로 저장한다. 원본도 한 PDF로 합쳐 보관한다.

    검사(형식·암호·쪽수·추출)는 파일마다 store_material과 같게 하고, 실패하면 몇 번째 파일인지 알려 준다.
    하나라도 실패하면 아무것도 저장하지 않는다.
    """
    pages: list[PageText] = []
    files: list[MaterialFile] = []
    writer = PdfWriter()
    for index, upload in enumerate(uploads):
        name = upload.filename or ""
        source = upload.file
        try:
            # store_material과 같은 형식 검사
            if not name.lower().endswith(".pdf") or source.read(5) != b"%PDF-":
                raise MaterialError(415, "unsupported_format", "PDF 형식의 파일을 선택해 주세요.")
            source.seek(0)
            file_pages = extract_pages(source)
            source.seek(0)
            try:
                writer.append(source)
            except Exception as exc:  # 텍스트는 읽혀도 합치기에 실패하는 손상 파일
                raise MaterialError(422, "unreadable_pdf", "PDF 페이지를 열 수 없습니다. 원본을 확인해 주세요.") from exc
        except MaterialError as exc:
            raise MaterialError(
                exc.status, exc.code, f"{index + 1}번째 파일({name}): {exc}", file_index=index, file_name=name,
            ) from exc
        offset = len(pages)
        pages.extend(
            PageText(page_number=offset + page.page_number, text=page.text, text_status=page.text_status)
            for page in file_pages
        )
        files.append(MaterialFile(file_name=name, first_page=offset + 1, page_count=len(file_pages)))
    material = CombinedMaterial(material_id=uuid4(), page_count=len(pages), pages=pages, files=files)
    MATERIALS_DIR.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=MATERIALS_DIR) as staging:
        directory = Path(staging)
        with (directory / "source.pdf").open("wb") as target:
            writer.write(target)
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
        material = TypeAdapter(CombinedMaterial | Material).validate_json((directory / "pages.json").read_bytes())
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


@router.post(
    "/batch", summary="PDF 여러 개를 한 자료로 업로드", status_code=201,
    description=f"files 필드에 PDF를 1~{MAX_FILES}개 올리면 올린 순서대로 이어 붙여 자료 하나(material_id 하나)로 "
    "저장한다. 쪽번호는 파일을 넘어 이어지고(files[].first_page로 각 파일의 시작 쪽을 알 수 있음), 원본도 한 PDF로 "
    "합쳐 GET /api/materials/{material_id}/source로 볼 수 있다. 파일마다 10 MiB·100쪽 이하. "
    "하나라도 실패하면 아무것도 저장하지 않으며, 오류에 실패한 파일의 위치(file_index, 0부터)와 이름(file_name)을 "
    "함께 돌려준다.",
    responses={status: {"model": ErrorResponse} for status in (413, 415, 422, 500)},
    openapi_extra={"requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
        "type": "object", "required": ["files"],
        "properties": {"files": {
            "type": "array", "items": {"type": "string", "format": "binary"},
            "description": f"PDF 1~{MAX_FILES}개 (파일마다 10 MiB, 100쪽 이하)",
        }},
    }}}}},
)
async def upload_materials(request: Request) -> CombinedMaterial:
    count_error = MaterialError(422, "invalid_file_count", f"files 필드에 PDF를 1~{MAX_FILES}개 올려 주세요.")
    if request.headers.get("content-type", "").partition(";")[0].lower() != "multipart/form-data":
        raise count_error
    parser = MultiFileParser(request.headers, request.stream(), max_files=MAX_FILES, max_fields=0)
    try:
        form = await parser.parse()
        try:
            uploads = form.getlist("files")
            if not uploads or len(uploads) != len(form.multi_items()) or not all(isinstance(u, UploadFile) for u in uploads):
                raise count_error
            return await run_in_threadpool(store_combined_material, uploads)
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
