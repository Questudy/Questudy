import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import auth_store, game_api, materials, question_api
from backend.main import app

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(materials, "MATERIALS_DIR", tmp_path / "materials")
    monkeypatch.setattr(game_api, "store", game_api.MapStore(tmp_path / "maps"))
    monkeypatch.setattr(game_api, "JOBS_DIR", tmp_path / "jobs")
    # 이 컴퓨터에 저장된 실제 ChatGPT 로그인을 테스트가 쓰지 않도록 비워 둔다
    monkeypatch.setattr(auth_store, "AUTH_FILE", tmp_path / "auth" / "chatgpt.json")
    monkeypatch.setattr(question_api, "session", {})
    with TestClient(app) as client:
        yield client


def sample_map(client, **body):
    response = client.post("/api/maps/sample", json=body or None)
    assert response.status_code == 201
    return response.json()["mapId"]


def act(client, map_id, **action):
    return client.post(f"/api/maps/{map_id}/actions", json=action)


def test_sample_map_appears_in_list_and_can_be_played(client):
    map_id = sample_map(client, title="운영체제 복습", difficulty="hard")
    rows = client.get("/api/maps").json()
    assert [r["mapId"] for r in rows] == [map_id]
    assert rows[0]["title"] == "운영체제 복습" and rows[0]["difficulty"] == "hard"
    assert rows[0]["progress"]["completed"] == 0 and rows[0]["progress"]["total"] > 0

    snapshot = client.get(f"/api/maps/{map_id}").json()
    assert snapshot["title"] == "운영체제 복습"
    assert snapshot["difficulty"]["level"] == game_api.DIFFICULTY["hard"][1]
    target = next(n for n in snapshot["session"]["reachable"] if n != snapshot["session"]["currentNodeId"])

    body = act(client, map_id, type="move", node_id=target).json()
    battle = body["snapshot"]["battle"]
    assert battle["nodeId"] == target and battle["current"]["question"]["options"]
    assert "answerIndex" not in json.dumps(battle["current"])  # 정답은 맞히기 전에 보내지 않는다

    # 대상 바꾸기 → 다른 몬스터의 문제가 나온다
    other = next(e["slot"] for e in battle["enemies"] if e["status"] == "waiting")
    body = act(client, map_id, type="select_target", enemy_slot=other).json()
    assert body["snapshot"]["battle"]["currentSlot"] == other

    # 진행 상태가 저장되어 다시 불러와도 같다 (나가기·이어하기)
    again = client.get(f"/api/maps/{map_id}").json()
    assert again["battle"]["currentSlot"] == other
    assert again["session"]["revision"] == body["snapshot"]["session"]["revision"]


def test_rule_errors_and_bad_actions(client):
    map_id = sample_map(client)
    response = act(client, map_id, type="answer", choice_index=0)
    assert response.status_code == 409 and response.json()["detail"]["code"] == "not_in_battle"
    response = act(client, map_id, type="fly")
    assert response.status_code == 422 and response.json()["detail"]["code"] == "invalid_action"
    assert client.get("/api/maps/../../etc").status_code == 404
    assert client.get("/api/maps/nope").json()["detail"]["code"] == "map_not_found"


def test_rename_favorite_and_delete(client):
    map_id = sample_map(client)
    response = client.patch(f"/api/maps/{map_id}", json={"title": "  "})
    assert response.status_code == 422 and response.json()["detail"]["code"] == "title_required"
    body = client.patch(f"/api/maps/{map_id}", json={"title": "새 이름", "favorite": True}).json()
    assert body["title"] == "새 이름" and body["favorite"] is True
    assert client.delete(f"/api/maps/{map_id}").status_code == 204
    assert client.get("/api/maps").json() == []
    assert client.delete(f"/api/maps/{map_id}").status_code == 404


def test_result_and_end_exploration(client):
    map_id = sample_map(client)
    assert act(client, map_id, type="end_exploration").status_code == 200
    result = client.get(f"/api/maps/{map_id}/result").json()
    assert result["status"] == "ended" and result["endReason"] == "user_ended"
    assert result["title"] == "운영체제 샘플"
    assert client.get("/api/maps").json()[0]["status"] == "ended"


def upload_fixture(client, name="cache-text.pdf"):
    response = client.post("/api/materials", files={"file": (name, (FIXTURES / name).read_bytes(), "application/pdf")})
    assert response.status_code == 201
    return response.json()


def fake_llm(material, *, can_generate=True, nodes=1):
    """범위 산정 JSON → 자료 원문에서 발췌한 문제 JSONL 순서로 답하는 가짜 LLM."""
    page = next(p for p in material["pages"] if p["text_status"] == "extracted")
    excerpt = page["text"].strip().splitlines()[0]
    calls = []

    def call(prompt):
        calls.append(prompt)
        if len(calls) == 1:
            return json.dumps({"can_generate": can_generate, "recommended_node_count": nodes if can_generate else 0,
                               "reason": "핵심 개념이 충분합니다." if can_generate else "자료가 너무 짧습니다."})
        count = int(prompt.split("생성할 문제 수: ")[1].split()[0])
        rows = [{"id": f"q{i}", "document_id": material["material_id"], "difficulty": "중",
                 "question": f"문제 {i}", "options": ["가", "나", "다", "라"], "answer_index": i % 4,
                 "explanation": "해설", "source_page": page["page_number"], "source_excerpt": excerpt}
                for i in range(count)]
        return "\n".join(json.dumps(r, ensure_ascii=False) for r in rows)

    return call, calls


def wait_job(client, job_id):
    for _ in range(200):
        job = client.get(f"/api/maps/jobs/{job_id}").json()
        if job["status"] != "running":
            return job
        time.sleep(0.01)
    raise AssertionError("작업이 끝나지 않았습니다")


@pytest.mark.parametrize("batch", [False, True], ids=["single", "batch"])
def test_generate_map_from_uploaded_pdf(client, monkeypatch, batch):
    if batch:
        names = ["cache-scan.pdf", "cache-text.pdf"]
        response = client.post("/api/materials/batch", files=[
            ("files", (name, (FIXTURES / name).read_bytes(), "application/pdf")) for name in names
        ])
        assert response.status_code == 201
        material = response.json()
    else:
        material = upload_fixture(client)
    llm, calls = fake_llm(material, nodes=2)
    monkeypatch.setattr(game_api, "_llm_caller", lambda: llm)
    response = client.post("/api/maps/generate", json={
        "material_id": material["material_id"], "title": "캐시 메모리", "difficulty": "normal", "file_name": "cache-text.pdf",
    })
    assert response.status_code == 202
    job = wait_job(client, response.json()["job_id"])
    assert job["status"] == "done", job
    assert job["question_count"] == 5 and len(calls) == 2  # 노드 2개 × 2.5
    assert "난이도: 중" in calls[1]
    row = client.get("/api/maps").json()[0]
    assert row["mapId"] == job["map_id"] and row["fileName"] == "cache-text.pdf" and row["title"] == "캐시 메모리"
    expected = [
        {"file_name": "cache-scan.pdf", "first_page": 1, "page_count": 1},
        {"file_name": "cache-text.pdf", "first_page": 2, "page_count": 1},
    ] if batch else []
    for suffix in ("", "/result"):
        assert client.get(f"/api/maps/{job['map_id']}{suffix}").json()["meta"]["files"] == expected


def test_generate_stops_when_material_is_too_short(client, monkeypatch):
    material = upload_fixture(client)
    llm, calls = fake_llm(material, can_generate=False)
    monkeypatch.setattr(game_api, "_llm_caller", lambda: llm)
    job_id = client.post("/api/maps/generate", json={
        "material_id": material["material_id"], "title": "짧은 자료", "difficulty": "easy",
    }).json()["job_id"]
    job = wait_job(client, job_id)
    assert job["status"] == "failed" and job["error"]["code"] == "insufficient_material"
    assert len(calls) == 1 and client.get("/api/maps").json() == []


def test_generate_requires_text_and_login(client):
    scan = upload_fixture(client, "cache-scan.pdf")
    response = client.post("/api/maps/generate", json={"material_id": scan["material_id"], "title": "스캔", "difficulty": "easy"})
    assert response.status_code == 422 and response.json()["detail"]["code"] == "no_text"
    text = upload_fixture(client)
    response = client.post("/api/maps/generate", json={"material_id": text["material_id"], "title": "글", "difficulty": "easy"})
    assert response.status_code == 401 and response.json()["detail"]["code"] == "auth_required"


def test_job_survives_restart_and_interrupted_job_is_reported(client, monkeypatch):
    job = game_api.Job(job_id="abc123", title="중단된 지도", stage="questions")
    game_api._save_job(job)
    body = client.get("/api/maps/jobs/abc123").json()
    assert body["status"] == "failed" and body["error"]["code"] == "interrupted" and body["title"] == "중단된 지도"
    assert client.get("/api/maps/jobs/..%2Fx").status_code == 404


def test_progress_is_reported_while_questions_are_made(client, monkeypatch):
    material = upload_fixture(client)
    llm, _ = fake_llm(material, nodes=2)
    monkeypatch.setattr(game_api, "_llm_caller", lambda: llm)
    job_id = client.post("/api/maps/generate", json={
        "material_id": material["material_id"], "title": "진행 표시", "difficulty": "hard",
    }).json()["job_id"]
    job = wait_job(client, job_id)
    assert job["status"] == "done" and job["questions_done"] == job["question_count"] == 5
    snapshot = client.get(f"/api/maps/{job['map_id']}").json()
    assert snapshot["difficulty"] == {"level": 3, "max": 3, "label": "상"}


def test_deleting_the_last_map_of_a_pdf_also_removes_the_pdf(client, monkeypatch):
    material = upload_fixture(client)
    monkeypatch.setattr(game_api, "_llm_caller", lambda: fake_llm(material, nodes=1)[0])  # 작업마다 새 가짜 LLM
    body = {"material_id": material["material_id"], "title": "같은 자료", "difficulty": "easy"}
    first = wait_job(client, client.post("/api/maps/generate", json=body).json()["job_id"])["map_id"]
    second = wait_job(client, client.post("/api/maps/generate", json=body).json()["job_id"])["map_id"]
    folder = materials.MATERIALS_DIR / material["material_id"]
    assert client.delete(f"/api/maps/{first}").status_code == 204
    assert folder.is_dir()  # 다른 지도가 아직 쓰고 있다
    assert client.delete(f"/api/maps/{second}").status_code == 204
    assert not folder.exists()
