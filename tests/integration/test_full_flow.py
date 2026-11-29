"""화면이 쓰는 API만으로 업로드부터 결과·복기·오답 노트·삭제까지 이어서 확인한다.

LLM은 자료 원문에서 발췌한 문제를 돌려주는 가짜 함수로 바꾼다. 화면이 모르는 정답은 저장된 지도 파일에서
읽어 '아는 학생'처럼 답한다 (일부러 한 번씩 틀린다).
"""

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import auth_store, game_api, materials, question_api
from backend.main import app

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(materials, "MATERIALS_DIR", tmp_path / "materials")
    monkeypatch.setattr(game_api, "store", game_api.MapStore(tmp_path / "maps"))
    monkeypatch.setattr(game_api, "JOBS_DIR", tmp_path / "jobs")
    monkeypatch.setattr(auth_store, "AUTH_FILE", tmp_path / "auth.json")
    monkeypatch.setattr(question_api, "session", {})
    with TestClient(app) as client:
        yield client


def fake_llm(material):
    pages = [p for p in material["pages"] if p["text_status"] == "extracted"]
    calls = []

    def call(prompt):
        calls.append(prompt)
        if "적정 지도 노드 수" in prompt:
            return '```json\n{"can_generate": true, "recommended_node_count": 3, "reason": "충분합니다."}\n```'
        count = int(prompt.split("생성할 문제 수: ")[1].split()[0])
        rows = []
        for i in range(count):
            page = pages[i % len(pages)]
            line = [ln for ln in page["text"].splitlines() if ln.strip()][0]
            rows.append({"id": f"x{i}", "document_id": "?", "difficulty": "중", "question": f"{line[:20]} 문제 {len(calls)}-{i}?",
                         "options": ["가", "나", "다", "라"], "answer_index": i % 4, "explanation": "해설입니다.",
                         "source_page": page["page_number"], "source_excerpt": line.strip(), "concept": "캐시 메모리"})
        return "\n".join(json.dumps(r, ensure_ascii=False) for r in rows)

    return call, calls


def answers(map_id):
    data = json.loads((game_api.store.root / map_id / "map.json").read_text(encoding="utf-8"))
    return {q["question"]: q["answer_index"] for q in data["questions"].values()}


def act(client, map_id, **action):
    response = client.post(f"/api/maps/{map_id}/actions", json=action)
    assert response.status_code == 200, response.json()
    return response.json()


def test_upload_generate_play_result_review_and_delete(client, monkeypatch):
    # 1) 자료 올리기 (화면: 지도 만들기 1단계)
    upload = client.post("/api/materials", files={"file": ("cache-mixed.pdf", (FIXTURES / "cache-mixed.pdf").read_bytes(), "application/pdf")})
    assert upload.status_code == 201
    material = upload.json()

    # 2) 지도 만들기 (2단계 → 생성 작업 → 진행 조회)
    llm, calls = fake_llm(material)
    monkeypatch.setattr(game_api, "_llm_caller", lambda: llm)
    job = client.post("/api/maps/generate", json={"material_id": material["material_id"], "title": "캐시 통합",
                                                  "difficulty": "normal", "file_name": "cache-mixed.pdf"}).json()
    for _ in range(300):
        job = client.get(f"/api/maps/jobs/{job['job_id']}").json()
        if job["status"] != "running":
            break
        time.sleep(0.01)
    assert job["status"] == "done", job
    map_id = job["map_id"]
    assert job["questions_done"] == job["question_count"] == 8  # 노드 3개 × 2.5
    key = answers(map_id)

    # 3) 탐험: 갈 수 있는 전투 노드를 모두 클리어한다
    snap = client.get(f"/api/maps/{map_id}").json()
    assert snap["difficulty"]["label"] == "중"
    assert any(n["title"] == "캐시 메모리" for n in snap["nodes"] if n["kind"] == "battle")  # concept가 노드 제목
    wrong_once = True
    while snap["session"]["status"] == "active":
        target = next(n for n in snap["session"]["reachable"]
                      if n not in snap["session"]["completed"] and any(x["id"] == n and x["kind"] == "battle" for x in snap["nodes"]))
        snap = act(client, map_id, type="move", node_id=target)["snapshot"]
        while snap["battle"]:
            current = snap["battle"]["current"]
            right = key[current["question"]["question"]]
            if wrong_once:  # 한 번 틀려서 오답 노트에 남긴다
                wrong_once = False
                snap = act(client, map_id, type="answer", choice_index=(right + 1) % 4)["snapshot"]
                continue
            snap = act(client, map_id, type="answer", choice_index=right, enemy_slot=current["slot"])["snapshot"]
        if snap["reward"]:
            snap = act(client, map_id, type="claim_reward", option_index=0)["snapshot"]

    # 4) 결과 (05-1)
    result = client.get(f"/api/maps/{map_id}/result").json()
    assert result["endReason"] == "completed" and result["progress"]["percent"] == 100
    assert result["outcomes"]["retry_correct"] == 1 and result["outcomes"]["unresolved"] == 0
    assert "playSeconds" in result["meta"]

    # 5) 종료한 지도에서도 복기와 오답 노트
    node = next(n for n in snap["nodes"] if n["kind"] == "battle" and n["wrongNoteCount"])
    note = client.get(f"/api/maps/{map_id}/wrong-note", params={"node_id": node["id"]}).json()
    assert note["total"] == 1 and note["nodes"][0]["entries"][0]["wrongChoices"]
    snap = act(client, map_id, type="start_review", node_id=node["id"])["snapshot"]
    while snap["review"]:
        snap = act(client, map_id, type="answer", choice_index=key[snap["review"]["current"]["question"]])["snapshot"]
    assert client.get(f"/api/maps/{map_id}/result").json()["outcomes"] == result["outcomes"]  # 복기는 결과를 바꾸지 않는다

    # 6) 삭제하면 지도와 PDF가 함께 지워진다
    assert client.delete(f"/api/maps/{map_id}").status_code == 204
    assert client.get("/api/maps").json() == []
    assert not (materials.MATERIALS_DIR / material["material_id"]).exists()
