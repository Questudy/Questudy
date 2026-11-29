import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from engine.devserver import create_app
from engine.samples import sample_jsonl, sample_question_set


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(root=tmp_path)) as c:
        yield c


def test_page_docs_and_sample_download(client):
    page = client.get("/")
    assert page.status_code == 200 and "AI 결과 JSON 올리기" in page.text
    assert client.get("/docs").status_code == 200
    sample = client.get("/api/engine/sample-questions")
    assert sample.status_code == 200 and sample.text == sample_jsonl()
    status = client.get("/api/engine/status").json()
    assert set(status) == {"enemyNames", "itemNames", "difficulty"} and status["difficulty"] == {"min": 1, "max": 10}


def upload(client, text, query="difficulty=6"):
    return client.post(f"/api/engine/maps?{query}", content=text.encode("utf-8"), headers={"Content-Type": "application/x-ndjson"})


def test_ai_json_upload_creates_playable_map(client, tmp_path):
    res = upload(client, sample_jsonl(), "difficulty=6&file_name=os.jsonl")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["documents"][0]["counts"] == {"하": 8, "중": 8, "상": 8}
    assert body["documents"][0]["pageCheck"] is False  # sample-os는 QS-4 자료가 아니다
    assert body["snapshot"]["difficulty"] == {"level": 6, "max": 10}
    map_id = body["mapId"]
    assert {"map.json", "state.json", "questions.jsonl"} <= {p.name for p in (tmp_path / map_id).iterdir()}
    assert client.get("/api/engine/maps").json()[0]["difficulty"] == 6

    act = lambda a: client.post(f"/api/engine/maps/{map_id}/actions", json=a)
    assert act({"type": "choose_difficulty", "node_id": "a1-1", "difficulty": "easy"}).status_code == 422
    battle = act({"type": "move", "node_id": "a1-1"}).json()["snapshot"]["battle"]
    assert battle["currentSlot"] == 0 and 2 <= battle["total"] <= 3 and "answerIndex" not in json.dumps(battle)
    # 순서대로: 보기를 하나씩 골라 첫 몬스터를 처치하면 다음 몬스터가 출제
    for i in range(4):
        res = act({"type": "answer", "choice_index": i})
        if res.json()["events"][0]["correct"]:
            break
    assert any(e["type"] in ("next_enemy", "battle_won") for e in res.json()["events"])
    assert act({"type": "move", "node_id": "start"}).json()["detail"]["code"] == "in_battle"
    assert act({"type": "teleport"}).status_code == 422
    assert client.get(f"/api/engine/maps/{map_id}/result").json()["mapId"] == map_id


def test_difficulty_is_required_when_creating_a_map(client):
    res = upload(client, sample_jsonl(), "")
    assert res.status_code == 422 and res.json()["detail"]["code"] == "difficulty_required"
    res = upload(client, sample_jsonl(), "difficulty=11")
    assert res.status_code == 422 and res.json()["detail"]["code"] == "invalid_difficulty"
    rows = [json.loads(line) for line in sample_jsonl().splitlines()]
    wrapped = json.dumps({"document_id": "sample-os", "difficulty_level": 9, "questions": rows}, ensure_ascii=False)
    res = client.post("/api/engine/maps", content=wrapped.encode("utf-8"), headers={"Content-Type": "application/json"})
    assert res.status_code == 200 and res.json()["snapshot"]["difficulty"]["level"] == 9
    assert client.post("/api/engine/maps/demo", json={}).json()["detail"]["code"] == "difficulty_required"


def test_review_and_wrong_note_through_the_api(client):
    map_id = client.post("/api/engine/maps/demo", json={"difficulty": 3, "seed": 7}).json()["mapId"]
    act = lambda a: client.post(f"/api/engine/maps/{map_id}/actions", json=a)
    note = client.get(f"/api/engine/maps/{map_id}/wrong-note?node_id=a1-1")
    assert note.status_code == 409 and note.json()["detail"]["code"] == "not_cleared"
    answers = {q.id: q.answer_index for q in sample_question_set().questions}
    snap = act({"type": "move", "node_id": "a1-1"}).json()["snapshot"]
    first = snap["battle"]["current"]["question"]["id"]
    act({"type": "answer", "choice_index": (answers[first] + 1) % 4})  # 첫 문제는 한 번 틀린다
    while snap["battle"]:
        snap = act({"type": "answer", "choice_index": answers[snap["battle"]["current"]["question"]["id"]]}).json()["snapshot"]
    snap = act({"type": "claim_reward", "option_index": 0}).json()["snapshot"]
    node = next(n for n in snap["nodes"] if n["id"] == "a1-1")
    note = client.get(f"/api/engine/maps/{map_id}/wrong-note?node_id=a1-1").json()
    assert node["cleared"] and node["reviewable"] and node["wrongNoteCount"] == note["total"] == 1
    entry = note["nodes"][0]["entries"][0]
    assert entry["questionId"] == first and entry["wrongChoices"] == [(answers[first] + 1) % 4] and "reveal" in entry

    snap = act({"type": "start_review", "node_id": "a1-1"}).json()["snapshot"]
    assert snap["session"]["phase"] == "review" and snap["review"]["index"] == 0
    assert act({"type": "move", "node_id": "start"}).json()["detail"]["code"] == "in_review"
    res = act({"type": "end_review"}).json()
    assert res["events"][0]["type"] == "review_ended" and res["snapshot"]["review"] is None
    assert client.get(f"/api/engine/maps/{map_id}/wrong-note").json()["nodes"][0]["nodeId"] == "a1-1"


def test_invalid_ai_json_reports_every_issue(client):
    rows = [json.loads(line) for line in sample_jsonl().splitlines()]
    rows[0]["difficulty"] = "최상"
    rows[3]["answer_index"] = 9
    text = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows)
    res = client.post("/api/engine/maps?difficulty=5", content=text.encode("utf-8"))
    assert res.status_code == 422
    detail = res.json()["detail"]
    assert detail["code"] == "invalid_question_data"
    assert [i["question_id"] for i in detail["issues"]] == [rows[0]["id"], rows[3]["id"]]
    # 잘못된 문제만 빼고 만들기
    res = client.post("/api/engine/maps?difficulty=5&skip_invalid=true", content=text.encode("utf-8"))
    assert res.status_code == 200 and len(res.json()["documents"][0]["skipped"]) == 2


def test_too_few_questions_is_reported(client):
    row = sample_jsonl().splitlines()[0]  # 몬스터 2마리를 채우려면 문제가 2개 이상 필요하다
    res = upload(client, row, "difficulty=5")
    assert res.status_code == 422 and res.json()["detail"]["code"] == "insufficient_questions"


def test_qs4_material_pages_are_used_for_checks(client, tmp_path, monkeypatch):
    from backend import materials

    monkeypatch.setattr(materials, "MATERIALS_DIR", tmp_path / "materials")
    pdf = (materials.Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "cache-text.pdf").open("rb")
    from starlette.datastructures import UploadFile

    material = materials.store_material(UploadFile(pdf, filename="cache-text.pdf"))
    page = next(p for p in material.pages if p.text.strip())
    excerpt = page.text.strip().splitlines()[0][:30]
    base = {"document_id": str(material.material_id), "question": "캐시 메모리에 대한 설명은?", "options": ["가", "나"],
            "answer_index": 0, "explanation": "자료 참고", "source_page": page.page_number, "source_excerpt": excerpt}
    rows = [dict(base, id=f"q{d}", difficulty=d) for d in "하중상"]
    ok = client.post("/api/engine/maps?difficulty=5", content="\n".join(json.dumps(r, ensure_ascii=False) for r in rows).encode())
    assert ok.status_code == 200, ok.text
    assert ok.json()["documents"][0]["pageCheck"] is True
    rows[1]["source_excerpt"] = "자료에 없는 문장입니다."
    bad = client.post("/api/engine/maps?difficulty=5", content="\n".join(json.dumps(r, ensure_ascii=False) for r in rows).encode())
    assert bad.status_code == 422 and "출처 문장 불일치" in bad.json()["detail"]["issues"][0]["message"]


def test_demo_maps_persist_and_restart(client, tmp_path):
    created = client.post("/api/engine/maps/demo", json={"difficulty": 5}).json()
    map_id = created["mapId"]
    assert created["snapshot"]["areas"][0]["documentId"] == "sample-os"
    big = client.post("/api/engine/maps/demo", json={"synthetic": 60, "seed": 3, "difficulty": 10}).json()
    assert big["snapshot"]["progress"]["total"] == 12 and big["snapshot"]["difficulty"]["level"] == 10
    client.post(f"/api/engine/maps/{map_id}/actions", json={"type": "end_exploration"})
    with TestClient(create_app(root=tmp_path)) as again:
        assert again.get(f"/api/engine/maps/{map_id}").json()["session"]["status"] == "ended"
        assert again.post(f"/api/engine/maps/{map_id}/restart").json()["session"]["status"] == "active"


# --------------------------------------------------------------------------- 리뷰 반영: 잘못된 입력은 500이 아니라 422
def _question(i, **overrides):
    row = {"id": f"q{i}", "document_id": "d1", "difficulty": "하", "question": "질문?", "options": ["가", "나"],
           "answer_index": 0, "explanation": "해설", "source_page": 1, "source_excerpt": "발췌"}
    row.update(overrides)
    return row


@pytest.mark.parametrize(
    ("payload", "where", "text"),
    [
        ({"document_id": "d1", "page_count": "six", "questions": [_question(1), _question(2)]}, "자료 정보", "page_count"),
        ([_question(1), _question(2, concept=None)], "2번째 문제", "concept"),
        ([_question(1, source_page=0), _question(2)], "1번째 문제", "source_page는 1 이상"),
        ({"document_id": "d1", "file_name": 3, "questions": [_question(1), _question(2)]}, "자료 정보", "file_name"),
    ],
)
def test_reviewed_bad_inputs_return_422_with_location(client, payload, where, text):
    res = client.post("/api/engine/maps?difficulty=5", content=json.dumps(payload, ensure_ascii=False).encode())
    assert res.status_code == 422, res.text
    issue = res.json()["detail"]["issues"][0]
    assert issue["where"] == where and text in issue["message"]


def test_no_input_shape_causes_a_server_error(tmp_path):
    bad_values = [None, True, 1.5, -1, 0, "", "six", [], {}, ["a"]]
    payloads = []
    for field in _question(1) | {"concept": "개념"}:
        payloads += [[_question(1, **{field: v}), _question(2)] for v in bad_values]
    for field in ("document_id", "material_id", "title", "file_name", "page_count", "difficulty_level", "level", "questions"):
        payloads += [{"document_id": "d1", "questions": [_question(1), _question(2)], field: v} for v in bad_values]
    payloads += [{"documents": v} for v in bad_values]
    bodies = [json.dumps(p, ensure_ascii=False).encode() for p in payloads]
    bodies += [b"", b"\xff\xfe", b"null", b"5", b'"x"', b"[]", b"{}", b"[[]]", b'{"questions": [null]}']
    with TestClient(create_app(root=tmp_path), raise_server_exceptions=False) as c:
        for body in bodies:
            status = c.post("/api/engine/maps?difficulty=5", content=body).status_code
            assert status in (200, 422), body


# --------------------------------------------------------------------------- PDF 올리기 → 테스트 지도
@pytest.fixture
def pdf_client(tmp_path, monkeypatch):
    from backend import materials

    monkeypatch.setattr(materials, "MATERIALS_DIR", tmp_path / "materials")
    with TestClient(create_app(root=tmp_path / "engine")) as c:
        yield c


def _upload_pdfs(client, *names):
    fixtures = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
    files = [("files", (name, (fixtures / name).read_bytes(), "application/pdf")) for name in names]
    return client.post("/api/materials/batch", files=files)


def test_pdfs_uploaded_together_become_one_material_and_one_area(pdf_client, tmp_path):
    uploaded = _upload_pdfs(pdf_client, "cache-text.pdf", "cache-mixed.pdf")
    assert uploaded.status_code == 201
    material = uploaded.json()
    assert material["page_count"] == 4 and [f["first_page"] for f in material["files"]] == [1, 2]
    assert pdf_client.get(f"/api/materials/{material['material_id']}/source").headers["content-type"] == "application/pdf"

    item = {"material_id": material["material_id"], "title": "cache-text + cache-mixed"}
    res = pdf_client.post("/api/engine/maps/from-pdfs", json={"difficulty": 3, "materials": [item]})
    assert res.status_code == 200, res.text
    body = res.json()
    assert [d["title"] for d in body["documents"]] == ["cache-text + cache-mixed"]
    assert body["documents"][0]["pageCheck"]  # 합친 자료의 쪽 텍스트로 쪽번호·발췌 검사
    snap = body["snapshot"]
    assert [a["documentId"] for a in snap["areas"]] == [material["material_id"]]  # 두 PDF가 영역 하나
    assert snap["difficulty"]["level"] == 3 and snap["title"].startswith("[테스트 문제]")
    saved = (tmp_path / "engine" / body["mapId"] / "questions.jsonl").read_text(encoding="utf-8").splitlines()
    pages = {json.loads(line)["source_page"] for line in saved}
    assert 1 in pages and pages & {2, 4}  # 두 파일(1쪽 / 2~4쪽)에서 모두 문제가 나온다
    battle = pdf_client.post(f"/api/engine/maps/{body['mapId']}/actions", json={"type": "move", "node_id": "a1-1"}).json()
    assert battle["snapshot"]["battle"]["current"]["question"]["question"].startswith("[테스트]")


def test_ai_json_for_a_combined_material_is_checked_with_continuous_page_numbers(pdf_client):
    material = _upload_pdfs(pdf_client, "cache-text.pdf", "cache-mixed.pdf").json()
    second_file_page = material["files"][1]["first_page"] + 2  # cache-mixed.pdf 3쪽 = 합친 자료 4쪽
    row = {"document_id": material["material_id"], "difficulty": "중", "question": "캐시 미스가 나면?", "options": ["가", "나"],
           "answer_index": 0, "explanation": "자료 참고", "source_excerpt": "캐시 미스가 발생하면"}
    good = [dict(row, id="q1", source_page=second_file_page), dict(row, id="q2", source_page=second_file_page)]
    res = pdf_client.post("/api/engine/maps?difficulty=4", content="\n".join(json.dumps(r, ensure_ascii=False) for r in good).encode())
    assert res.status_code == 200 and res.json()["documents"][0]["pageCheck"]
    wrong = [dict(row, id="q1", source_page=3), dict(row, id="q2", source_page=5)]  # 파일 안 쪽번호(3)·범위 밖(5)
    res = pdf_client.post("/api/engine/maps?difficulty=4", content="\n".join(json.dumps(r, ensure_ascii=False) for r in wrong).encode())
    assert res.status_code == 422
    assert [i["question_id"] for i in res.json()["detail"]["issues"]] == ["q1", "q2"]


def test_pdf_test_map_errors(pdf_client):
    from uuid import uuid4

    scan = _upload_pdfs(pdf_client, "cache-scan.pdf").json()["material_id"]
    res = pdf_client.post("/api/engine/maps/from-pdfs", json={"difficulty": 3, "materials": [{"material_id": scan, "title": "scan.pdf"}]})
    assert res.status_code == 422 and res.json()["detail"]["code"] == "not_enough_text"
    res = pdf_client.post("/api/engine/maps/from-pdfs", json={"difficulty": 3, "materials": [{"material_id": str(uuid4())}]})
    assert res.status_code == 404 and res.json()["code"] == "material_not_found"
    text = _upload_pdfs(pdf_client, "cache-text.pdf").json()["material_id"]
    res = pdf_client.post("/api/engine/maps/from-pdfs", json={"materials": [{"material_id": text}]})
    assert res.status_code == 422 and res.json()["detail"]["code"] == "difficulty_required"
    res = pdf_client.post("/api/engine/maps/from-pdfs", json={"difficulty": 3, "materials": []})
    assert res.status_code == 422 and res.json()["detail"]["code"] == "no_materials"
    bad = pdf_client.post("/api/materials/batch", files=[("files", ("notes.txt", b"%PDF-", "application/pdf"))])
    assert bad.status_code == 415 and bad.json()["file_name"] == "notes.txt"
