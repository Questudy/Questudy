"""PDF 여러 개를 한 자료로 업로드 (POST /api/materials/batch)."""

from io import BytesIO
from pathlib import Path
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from backend import materials
from backend.main import app
from backend.tests.test_materials import FIXTURES, INTRO, MISS, blank_pdf


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(materials, "MATERIALS_DIR", tmp_path / "materials")
    with TestClient(app) as client:
        yield client


def upload_many(client, items, field="files"):
    return client.post("/api/materials/batch", files=[(field, (name, data, "application/pdf")) for name, data in items])


def stored_ids():
    if not materials.MATERIALS_DIR.exists():
        return []
    return sorted(entry.name for entry in materials.MATERIALS_DIR.iterdir())


def exact_limit_pdf():
    pdf = blank_pdf(1)
    prefix, tail = pdf.rsplit(b"startxref", 1)
    padding = b" " * (materials.MAX_BYTES - len(pdf) - 1) + b"\n"
    return prefix + padding + b"startxref" + tail


def test_pdfs_are_combined_into_one_material(client):
    kinds = {"text": [INTRO], "scan": [""], "mixed": [INTRO, "", MISS]}
    items = [(f"cache-{kind}.pdf", (FIXTURES / f"cache-{kind}.pdf").read_bytes()) for kind in kinds]
    response = upload_many(client, items)
    assert response.status_code == 201
    body = response.json()
    # 자료 하나, 쪽번호는 파일 순서대로 이어진다
    assert body["page_count"] == 5
    assert [(p["page_number"], p["text"]) for p in body["pages"]] == list(enumerate([INTRO, "", INTRO, "", MISS], 1))
    assert [p["text_status"] for p in body["pages"]] == ["extracted", "no_text", "extracted", "no_text", "extracted"]
    assert body["files"] == [
        {"file_name": "cache-text.pdf", "first_page": 1, "page_count": 1},
        {"file_name": "cache-scan.pdf", "first_page": 2, "page_count": 1},
        {"file_name": "cache-mixed.pdf", "first_page": 3, "page_count": 3},
    ]
    assert stored_ids() == [body["material_id"]]
    # QS-6·엔진이 쓰는 load_material로 일반 자료처럼 읽히고, 원본은 합친 PDF 한 개다
    source, stored = materials.load_material(UUID(body["material_id"]))
    assert stored.page_count == 5 and [p.text for p in stored.pages] == [p["text"] for p in body["pages"]]
    merged = PdfReader(BytesIO(client.get(f"/api/materials/{body['material_id']}/source").content))
    assert len(merged.pages) == 5
    assert [page.extract_text() for page in merged.pages] == [p["text"] for p in body["pages"]]
    assert source.read_bytes()[:5] == b"%PDF-"


def test_one_file_is_allowed_and_maximum_is_enforced(client):
    pdf = (FIXTURES / "cache-text.pdf").read_bytes()
    one = upload_many(client, [("a.pdf", pdf)])
    assert one.status_code == 201 and one.json()["files"] == [{"file_name": "a.pdf", "first_page": 1, "page_count": 1}]
    most = upload_many(client, [(f"{i}.pdf", pdf) for i in range(materials.MAX_FILES)])
    assert most.status_code == 201 and most.json()["page_count"] == materials.MAX_FILES
    before = stored_ids()
    response = upload_many(client, [(f"{i}.pdf", pdf) for i in range(materials.MAX_FILES + 1)])
    assert response.status_code == 422 and response.json()["code"] == "invalid_file_count"
    assert stored_ids() == before


@pytest.mark.parametrize("parts", [[], [("file", "a.pdf")], [("files", "a.pdf"), ("file", "b.pdf")]])
def test_wrong_fields_are_rejected(client, parts):
    files = [(field, (name, b"%PDF-", "application/pdf")) for field, name in parts]
    response = client.post("/api/materials/batch", files=files)
    assert response.status_code == 422 and response.json()["code"] == "invalid_file_count"
    response = client.post("/api/materials/batch", data={"files": "text"})  # 파일이 아닌 값
    assert response.status_code == 422 and response.json()["code"] == "invalid_file_count"
    assert stored_ids() == []


@pytest.mark.parametrize(("bad_name", "bad_data", "status", "code"), [
    ("notes.txt", b"%PDF-", 415, "unsupported_format"),
    ("broken.pdf", b"%PDF-1.7\nbroken", 422, "unreadable_pdf"),
    ("long.pdf", blank_pdf(101), 413, "limit_exceeded"),
])
def test_one_bad_file_stores_nothing_and_names_the_file(client, bad_name, bad_data, status, code):
    good = (FIXTURES / "cache-text.pdf").read_bytes()
    response = upload_many(client, [("first.pdf", good), (bad_name, bad_data), ("third.pdf", good)])
    assert response.status_code == status
    body = response.json()
    assert body["code"] == code and body["file_index"] == 1 and body["file_name"] == bad_name
    assert body["message"].startswith(f"2번째 파일({bad_name}): ")
    assert stored_ids() == []  # 앞서 저장한 첫 번째 파일도 지운다
    retry = upload_many(client, [("first.pdf", good), ("third.pdf", good)])
    assert retry.status_code == 201 and retry.json()["page_count"] == 2 and len(stored_ids()) == 1


def test_size_limit_applies_to_each_file(client):
    exact = exact_limit_pdf()
    ok = upload_many(client, [("a.pdf", exact), ("b.pdf", exact)])  # 합계는 한도의 두 배지만 파일마다 한도 이하
    assert ok.status_code == 201 and ok.json()["page_count"] == 2
    before = stored_ids()
    too_large = upload_many(client, [("a.pdf", exact), ("b.pdf", exact + b"\n")])
    assert too_large.status_code == 413
    assert too_large.json()["code"] == "limit_exceeded" and too_large.json()["file_index"] == 1
    assert stored_ids() == before


def test_storage_failure_stores_nothing(client, monkeypatch):
    data = (FIXTURES / "cache-text.pdf").read_bytes()

    def fail_write(*args, **kwargs):
        raise OSError("fixture disk full")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "write_text", fail_write)
        response = upload_many(client, [("a.pdf", data), ("b.pdf", data)])
    assert response.status_code == 500 and response.json()["code"] == "storage_failed"
    assert stored_ids() == []
    assert upload_many(client, [("a.pdf", data), ("b.pdf", data)]).status_code == 201


def test_single_upload_errors_keep_their_shape(client):
    response = client.post("/api/materials", files={"file": ("notes.txt", b"%PDF-", "application/pdf")})
    assert response.status_code == 415
    assert response.json() == {"code": "unsupported_format", "message": "PDF 형식의 파일을 선택해 주세요."}
