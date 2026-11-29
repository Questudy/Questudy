from io import BytesIO
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pypdf import PageObject, PdfWriter

from backend import materials
from backend.main import app


FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
INTRO = "컴퓨터 구조 · 캐시 메모리\n캐시는 자주 쓰는 데이터의 사본을 저장한다.\n"
MISS = "캐시 미스\n캐시 미스가 발생하면 다음 메모리 계층에서 데이터를 찾는다.\n"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(materials, "MATERIALS_DIR", tmp_path / "materials")
    with TestClient(app) as client:
        yield client


def upload(client, data, name="자료.pdf"):
    return client.post("/api/materials", files={"file": (name, data, "application/pdf")})


def blank_pdf(count=1, password=None):
    writer = PdfWriter()
    for _ in range(count):
        writer.add_blank_page(width=100, height=100)
    if password:
        writer.encrypt(password)
    stream = BytesIO()
    writer.write(stream)
    return stream.getvalue()


@pytest.mark.parametrize(("kind", "texts"), [
    ("text", [INTRO]), ("scan", [""]), ("mixed", [INTRO, "", MISS]),
])
def test_material_round_trip(client, kind, texts):
    original = (FIXTURES / f"cache-{kind}.pdf").read_bytes()
    response = upload(client, original, "CACHE.PDF")
    assert response.status_code == 201
    body = response.json()
    assert body["page_count"] == len(texts)
    assert body["pages"] == [
        {"page_number": n, "text": text, "text_status": "extracted" if text else "no_text"}
        for n, text in enumerate(texts, 1)
    ]
    material_id = UUID(body["material_id"])
    source, stored = materials.load_material(material_id)
    assert stored.model_dump(mode="json") == body
    assert source.read_bytes() == original
    pdf = client.get(f"/api/materials/{material_id}/source")
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content == original


@pytest.mark.parametrize("fields", [[], ["file", "file"], ["file", "extra"], ["other"]])
def test_exactly_one_file(client, fields):
    files = [(field, ("test.pdf", b"%PDF-", "application/pdf")) for field in fields]
    response = client.post("/api/materials", files=files)
    assert response.status_code == 422
    assert response.json()["code"] == "invalid_file_count"


@pytest.mark.parametrize(("name", "data", "status", "code"), [
    ("lecture.txt", b"%PDF-", 415, "unsupported_format"),
    ("lecture.pdf", b"not a PDF", 415, "unsupported_format"),
    ("lecture.pdf", b"%PDF-1.7\nbroken", 422, "unreadable_pdf"),
    ("lecture.pdf", blank_pdf(0), 422, "unreadable_pdf"),
    ("lecture.pdf", blank_pdf(password="fixture"), 422, "unreadable_pdf"),
    ("lecture.pdf", blank_pdf(101), 413, "limit_exceeded"),
])
def test_invalid_pdf(client, name, data, status, code):
    response = upload(client, data, name)
    assert response.status_code == status
    assert response.json()["code"] == code
    assert response.json()["message"]
    assert not materials.MATERIALS_DIR.exists()


def test_inclusive_limits_and_retry(client):
    pdf = blank_pdf(100)
    # startxref 앞의 공백은 객체 오프셋과 EOF를 보존한다.
    prefix, tail = pdf.rsplit(b"startxref", 1)
    padding = b" " * (materials.MAX_BYTES - len(pdf) - 1) + b"\n"
    exact = prefix + padding + b"startxref" + tail
    too_large = upload(client, exact + b"\n")
    assert too_large.status_code == 413
    assert too_large.json()["code"] == "limit_exceeded"
    response = upload(client, exact)
    assert response.status_code == 201
    assert response.json()["page_count"] == 100


def test_partial_extraction_retains_original(client, monkeypatch):
    extract = PageObject.extract_text

    def fail_second_page(page):
        if page.page_number == 1:
            raise ValueError("fixture content error")
        return extract(page)

    monkeypatch.setattr(PageObject, "extract_text", fail_second_page)
    original = (FIXTURES / "cache-mixed.pdf").read_bytes()
    response = upload(client, original)
    assert response.status_code == 201
    body = response.json()
    assert body["pages"][1] == {"page_number": 2, "text": "", "text_status": "extraction_failed"}
    assert body["pages"][2]["text"] == MISS
    assert client.get(f"/api/materials/{body['material_id']}/source").content == original


def test_failed_save_removes_only_staging_and_retry_works(client, monkeypatch):
    data = (FIXTURES / "cache-text.pdf").read_bytes()
    first = upload(client, data).json()["material_id"]

    def fail_write(*args, **kwargs):
        raise OSError("fixture disk full")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "write_text", fail_write)
        response = upload(client, data)
    assert response.status_code == 500
    assert response.json()["code"] == "storage_failed"
    assert [entry.name for entry in materials.MATERIALS_DIR.iterdir()] == [first]
    assert client.get(f"/api/materials/{first}/source").content == data
    retry = upload(client, data)
    assert retry.status_code == 201
    assert retry.json()["material_id"] != first


def test_unknown_material(client):
    response = client.get(f"/api/materials/{uuid4()}/source")
    assert response.status_code == 404
    assert response.json()["code"] == "material_not_found"
