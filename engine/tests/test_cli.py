import json
from pathlib import Path

import pytest
from starlette.datastructures import UploadFile

from engine.__main__ import main
from engine.game import GameMap, validate_map
from engine.samples import sample_jsonl

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def qs4_material(tmp_path, monkeypatch):
    """QS-4(backend.materials)로 실제 PDF를 저장하고 (자료, pages.json 경로)를 돌려준다."""
    from backend import materials

    monkeypatch.setattr(materials, "MATERIALS_DIR", tmp_path / "materials")
    with (ROOT / "tests" / "fixtures" / "cache-text.pdf").open("rb") as pdf:
        material = materials.store_material(UploadFile(pdf, filename="cache-text.pdf"))
    pages_json = tmp_path / "materials" / str(material.material_id) / "pages.json"
    assert isinstance(json.loads(pages_json.read_text(encoding="utf-8"))["pages"], list)  # QS-4 형식은 목록
    return material, pages_json


def _questions_for(material, excerpt_override=None):
    page = next(p for p in material.pages if p.text.strip())
    excerpt = excerpt_override or page.text.strip().splitlines()[0][:30]
    base = {"document_id": str(material.material_id), "difficulty": "중", "question": "캐시 메모리에 대한 설명은?",
            "options": ["가", "나"], "answer_index": 0, "explanation": "자료 참고",
            "source_page": page.page_number, "source_excerpt": excerpt}
    return "\n".join(json.dumps(dict(base, id=f"q{i}"), ensure_ascii=False) for i in range(3))


def test_new_accepts_real_qs4_pages_json(qs4_material, tmp_path, capsys):
    material, pages_json = qs4_material
    questions = tmp_path / "questions.jsonl"
    questions.write_text(_questions_for(material), encoding="utf-8")
    out = tmp_path / "out"
    code = main(["new", str(questions), "--pages", str(pages_json), "--difficulty", "2", "--out", str(out)])
    assert code == 0, capsys.readouterr().out
    game_map = GameMap.model_validate_json((out / "map.json").read_text(encoding="utf-8"))
    assert validate_map(game_map) == [] and game_map.difficulty == 2
    assert game_map.areas[0].page_count == material.page_count  # 쪽수도 pages.json에서 읽는다


def test_new_checks_excerpts_against_qs4_pages(qs4_material, tmp_path, capsys):
    material, pages_json = qs4_material
    questions = tmp_path / "questions.jsonl"
    questions.write_text(_questions_for(material, excerpt_override="자료에 없는 문장입니다."), encoding="utf-8")
    code = main(["new", str(questions), "--pages", str(pages_json), "--difficulty", "2", "--out", str(tmp_path / "o")])
    assert code == 1 and "출처 문장 불일치" in capsys.readouterr().out


def test_new_accepts_page_number_to_text_maps(tmp_path):
    questions = tmp_path / "q.jsonl"
    questions.write_text(sample_jsonl(), encoding="utf-8")
    sample_pages = ROOT / "engine" / "samples" / "sample_pages.json"  # {"pages": {"1": "…"}} 모양
    assert main(["new", str(questions), "--pages", str(sample_pages), "--difficulty", "2", "--out", str(tmp_path / "a")]) == 0
    plain = tmp_path / "plain.json"  # {"1": "…"} 모양
    plain.write_text(json.dumps(json.loads(sample_pages.read_text(encoding="utf-8"))["pages"], ensure_ascii=False), encoding="utf-8")
    assert main(["new", str(questions), "--pages", str(plain), "--difficulty", "2", "--out", str(tmp_path / "b")]) == 0


@pytest.mark.parametrize(
    "content",
    ['{"pages": 3}', '{"pages": [{"page_number": "1", "text": "x"}]}', '{"pages": {"one": "x"}}', "[1, 2]",
     '{"pages": []}', '{"page_count": "six", "pages": {"1": "x"}}', "not json", '{"pages": {"0": "x"}}'],
)
def test_broken_pages_file_is_reported_not_crashed(tmp_path, capsys, content):
    questions = tmp_path / "q.jsonl"
    questions.write_text(sample_jsonl(), encoding="utf-8")
    pages = tmp_path / "pages.json"
    pages.write_text(content, encoding="utf-8")
    assert main(["new", str(questions), "--pages", str(pages), "--difficulty", "2", "--out", str(tmp_path / "o")]) == 1
    assert "쪽 텍스트 파일을 쓸 수 없습니다" in capsys.readouterr().out


def test_missing_files_are_reported(tmp_path, capsys):
    assert main(["new", str(tmp_path / "none.jsonl"), "--difficulty", "2"]) == 1
    assert "파일을 읽을 수 없습니다" in capsys.readouterr().out
