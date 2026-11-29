"""Questudy 엔진 개발용 명령. 저장소 루트에서 실행한다.

    uv run --locked python -m engine serve                    # 브라우저 확인 페이지 (http://127.0.0.1:8001)
    uv run --locked python -m engine new 문제.jsonl --difficulty 6   # AI가 만든 문제 JSON으로 지도 만들기 (난이도 1~10)
    uv run --locked python -m engine demo                     # 샘플 AI 결과로 지도 만들기 (난이도 5)
    uv run --locked python -m engine play .local/engine/demo/map.json
    uv run --locked python -m engine simulate --knowledge 0.3 0.5 0.7 0.9
    uv run --locked python -m engine check 지도.json

결과는 기본적으로 Git에서 제외된 .local/engine/ 아래에 저장한다.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from .game import (
    MAX_DIFFICULTY,
    MIN_DIFFICULTY,
    GameConfig,
    GameMap,
    GameRuleError,
    PlayState,
    apply_action,
    build_result,
    build_snapshot,
    build_wrong_note,
    new_play_state,
    validate_map,
)
from .game.mapgen import MapGenerationError, generate_map
from .game.simulate import simulate, synthetic_source
from .questions import (
    QuestionDataError,
    load_question_sets,
    parse_page_texts,
    questions_to_jsonl,
)
from .samples import sample_question_set

DEFAULT_ROOT = Path(".local") / "engine"


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _out_dir(arg: str | None, name: str) -> Path:
    if arg:
        return Path(arg)
    return DEFAULT_ROOT / f"{name}-{datetime.now().astimezone():%Y%m%d-%H%M%S}"


def _progress(stage: str, done: int, total: int) -> None:
    print(f"\r  {stage}: {done}/{total}   ", end="" if done < total else "\n", flush=True)


def _ask_difficulty() -> int | None:
    """터미널에서 지도 난이도를 묻는다. 입력할 수 없으면 None."""
    if not sys.stdin.isatty():
        return None
    while True:
        try:
            raw = input(f"지도 난이도를 고르세요 ({MIN_DIFFICULTY}~{MAX_DIFFICULTY}): ").strip()
        except EOFError:
            return None
        if raw.isdigit() and MIN_DIFFICULTY <= int(raw) <= MAX_DIFFICULTY:
            return int(raw)
        print(f"  {MIN_DIFFICULTY}부터 {MAX_DIFFICULTY} 사이의 숫자를 입력해 주세요.")


# ------------------------------------------------------------------ new
def cmd_new(args) -> int:
    path = Path(args.questions)
    page_count, page_texts = args.page_count, None
    if page_count is not None and page_count < 1:
        print("--page-count는 1 이상이어야 합니다.")
        return 1
    try:
        question_bytes = path.read_bytes()
        if args.pages:
            file_pages, page_texts = parse_page_texts(Path(args.pages).read_bytes())
            page_count = page_count or file_pages or max(page_texts)
    except OSError as exc:
        print(f"파일을 읽을 수 없습니다: {exc.filename} ({exc.strerror})")
        return 1
    except QuestionDataError as exc:
        print(f"쪽 텍스트 파일을 쓸 수 없습니다: {exc.issues[0]}")
        return 1
    try:
        sets = load_question_sets(
            question_bytes, title=args.title, file_name=path.name, page_count=page_count,
            page_texts=page_texts, skip_invalid=args.skip_invalid,
        )
        difficulty = args.difficulty
        if difficulty is None and not any(s.difficulty_level for s in sets):
            difficulty = _ask_difficulty()
        game_map = generate_map(sets, difficulty=difficulty, seed=args.seed)
    except QuestionDataError as exc:
        print(f"문제 데이터를 쓸 수 없습니다 ({len(exc.issues)}건). QS-5 형식을 확인해 주세요.")
        for issue in exc.issues[:50]:
            print(f"  - {issue}")
        return 1
    except MapGenerationError as exc:
        print(f"[{exc.code}] {exc.message}")
        return 1
    out = _out_dir(args.out, path.stem)
    _write_json(out / "map.json", game_map.model_dump(mode="json"))
    (out / "questions.jsonl").write_text(questions_to_jsonl([q for s in sets for q in s.questions]), encoding="utf-8")
    for s in sets:
        skipped = f", 뺀 문제 {len(s.skipped)}개" if s.skipped else ""
        print(f"{s.title} ({s.document_id}): 문제 {len(s.questions)}개{skipped}")
    print(f"지도 생성 완료: 난이도 {game_map.difficulty}, 전투 노드 {len(game_map.battle_ids)}개 → {out / 'map.json'}")
    print(f"플레이: uv run --locked python -m engine play {out / 'map.json'}")
    return 0


# ------------------------------------------------------------------ demo
def cmd_demo(args) -> int:
    out = Path(args.out) if args.out else DEFAULT_ROOT / "demo"
    try:
        if args.synthetic:
            game_map = generate_map([synthetic_source(args.synthetic)], difficulty=args.difficulty, seed=args.seed, title="시뮬레이션 지도")
            print(f"가짜 문제로 만든 화면 확인용 지도: 난이도 {game_map.difficulty}, 전투 노드 {len(game_map.battle_ids)}개")
        else:
            game_map = generate_map([sample_question_set()], difficulty=args.difficulty, seed=args.seed)
            print(f"샘플 AI 결과(운영체제 6쪽, 24문제)로 만든 지도: 난이도 {game_map.difficulty}, 전투 노드 {len(game_map.battle_ids)}개")
    except MapGenerationError as exc:
        print(f"[{exc.code}] {exc.message}")
        return 1
    _write_json(out / "map.json", game_map.model_dump(mode="json"))
    state = new_play_state(game_map)
    _write_json(out / "snapshot.json", build_snapshot(game_map, state))
    print(f"저장: {out / 'map.json'}, {out / 'snapshot.json'} (첫 화면 응답 예시)")
    print(f"플레이: uv run --locked python -m engine play {out / 'map.json'}")
    return 0


# ------------------------------------------------------------------ play
def _load_map(path: str) -> GameMap:
    return GameMap.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))


def _print_options(options: list[str], tried: list[int]) -> None:
    for i, option in enumerate(options):
        mark = " (오답)" if i in tried else ""
        print(f"      {i + 1}. {option}{mark}")


def _print_state(game_map: GameMap, state: PlayState) -> list[str]:
    snap = build_snapshot(game_map, state)
    p = snap["progress"]
    inv = snap["inventory"]
    print()
    print(f"[난이도 {game_map.difficulty}] HP {state.hp}/{state.max_hp}  회복 {inv.get('recovery', 0)}  PASS {inv.get('pass', 0)}  "
          f"진행도 {p['completed']}/{p['total']} ({p['percent']}%)")
    if snap["review"]:
        r = snap["review"]
        c = r["current"]
        print(f"[복기] {r['nodeId']} {r['index'] + 1}/{r['total']}번째 문제 (HP·아이템·진행에 영향 없음)")
        print(f"  {c['question']}")
        _print_options(c["options"], c["triedChoices"])
        print("  명령: a <보기번호> | stop(복기 그만하기)")
        return []
    if snap["battle"]:
        b = snap["battle"]
        retry = f"  ({b['attempt']}번째 도전)" if b["attempt"] > 1 else ""
        marks = {"current": "▶", "waiting": "·", "defeated": "✓", "passed": "P", "excluded": "x"}
        queue = " ".join(f"{marks[e['status']]}{e['slot'] + 1}" for e in b["enemies"])
        print(f"[전투] {b['nodeId']}{retry}  몬스터 {queue}")
        c = b["current"]
        print(f"  몬스터 {c['slot'] + 1} ({c['kind']})의 문제 (틀리면 HP -{c['damageIfWrong']}): {c['question']['question']}")
        _print_options(c["question"]["options"], c["question"]["triedChoices"])
        print("  명령: a <보기번호> | pass | x [이유] | heal | q(나가기) | end(탐험 종료)")
        return []
    if snap["reward"]:
        print("[보상] 하나를 고르세요:")
        for o in snap["reward"]["options"]:
            print(f"  {o['index'] + 1}. {o['item']} ×{o['quantity']}")
        return []
    nodes = {n["id"]: n for n in snap["nodes"]}
    if not state.active:
        cleared = [n for n in snap["nodes"] if n["cleared"]]
        print("지도가 종료되었어요. 클리어한 노드는 복기하거나 오답 노트를 볼 수 있어요:")
        for n in cleared:
            print(f"  {n['id']} {n['title']} (오답 노트 {n['wrongNoteCount']}문제)")
        print("  명령: review <노드ID> | note [노드ID] | q(나가기)")
        return []
    current = nodes[state.current_node_id]
    print(f"현재: {current['id']} {current['title']}")
    choices = [n for n in snap["session"]["reachable"] if n != state.current_node_id]
    for i, node_id in enumerate(choices, start=1):
        n = nodes[node_id]
        if n["kind"] == "start":
            tag = "출발점"
        elif n["cleared"]:
            tag = f"클리어 · 오답 노트 {n['wrongNoteCount']}"
        else:
            tag = f"몬스터 {n['monsterCount']}"
        print(f"  {i}. {node_id} [{n['kind']}] {n['title']} ({tag})")
    print("  명령: <번호>로 이동 | review [노드ID](클리어한 노드 복기) | note [노드ID](오답 노트) | heal | q(나가기) | end(탐험 종료)")
    return choices


def _print_wrong_note(game_map: GameMap, state: PlayState, node_id: str | None) -> None:
    note = build_wrong_note(game_map, state, node_id)
    if not note["total"]:
        print("  오답 노트가 비어 있어요. (틀린 문제가 없어요)")
        return
    for node in note["nodes"]:
        if not node["entries"]:
            continue
        print(f"  [{node['nodeId']}] {node['title']}")
        for e in node["entries"]:
            r = e["reveal"]
            wrong = ", ".join(str(c + 1) for c in e["wrongChoices"]) or "-"
            again = f", 복기 오답 {', '.join(str(c + 1) for c in e['reviewWrongChoices'])}" if e["reviewWrongChoices"] else ""
            passed = " (PASS)" if e["outcome"] == "passed" else ""
            print(f"    Q. {e['question']}{passed}")
            print(f"       고른 오답 {wrong}{again} → 정답 {r['answerIndex'] + 1}. {e['options'][r['answerIndex']]}")
            print(f"       해설: {r['explanation']}  (근거 p.{r['sourcePage']})")


def cmd_play(args) -> int:
    game_map = _load_map(args.map)
    problems = validate_map(game_map)
    if problems:
        print("지도 검증 실패:", problems)
        return 1
    state_path = Path(args.state) if args.state else Path(args.map).with_suffix(".state.json")
    if state_path.exists() and not args.new:
        state = PlayState.model_validate(json.loads(state_path.read_text(encoding="utf-8")))
        print(f"이어 하기: {state_path} (revision {state.revision})")
    else:
        state = new_play_state(game_map)
        print(f"새로 시작: {game_map.title}")
    was_active = state.active
    while True:
        if was_active and not state.active:
            result = build_result(game_map, state)
            print()
            print(f"결과: {result['endReason']}  진행도 {result['progress']['percent']}%  문제별 {result['outcomes']}")
            _write_json(state_path.with_name(state_path.stem.replace(".state", "") + ".result.json"), result)
            was_active = False
        choices = _print_state(game_map, state)
        try:
            line = input("> ").strip()
        except EOFError:
            line = "q"
        if not line:
            continue
        parts = line.split(maxsplit=2)
        cmd = parts[0].lower()
        if cmd == "q":
            print(f"저장 후 나갑니다: {state_path}")
            break
        if cmd == "note":
            try:
                _print_wrong_note(game_map, state, parts[1] if len(parts) > 1 else None)
            except GameRuleError as exc:
                print(f"  ✗ {exc.message} [{exc.code}]")
            continue
        action: dict | None = None
        try:
            if state.pending_reward and cmd.isdigit():
                action = {"type": "claim_reward", "option_index": int(cmd) - 1}
            elif cmd.isdigit():
                action = {"type": "move", "node_id": choices[int(cmd) - 1]}
            elif cmd == "review":
                action = {"type": "start_review", "node_id": parts[1] if len(parts) > 1 else state.current_node_id}
            elif cmd == "stop":
                action = {"type": "end_review"}
            elif cmd == "a":
                action = {"type": "answer", "choice_index": int(parts[1]) - 1}
            elif cmd == "pass":
                action = {"type": "use_item", "item": "pass"}
            elif cmd == "heal":
                action = {"type": "use_item", "item": "recovery"}
            elif cmd == "x":
                action = {"type": "exclude_question", "reason": line.partition(" ")[2]}
            elif cmd == "end":
                action = {"type": "end_exploration"}
        except (IndexError, ValueError):
            action = None
        if action is None:
            print("명령을 이해하지 못했어요.")
            continue
        try:
            result = apply_action(game_map, state, action)
        except GameRuleError as exc:
            print(f"  ✗ {exc.message} [{exc.code}]")
            continue
        except Exception as exc:  # noqa: BLE001 - 입력 형식 오류
            print(f"  ✗ 잘못된 입력: {exc}")
            continue
        state = result.state
        _write_json(state_path, state.model_dump(mode="json"))
        for event in result.events:
            _print_event(event)
    return 0


def _print_event(event: dict) -> None:
    t = event["type"]
    if t == "answer_judged":
        if event["correct"]:
            r = event["reveal"]
            print(f"  ○ 정답! 해설: {r['explanation']}")
            print(f"    근거 p.{r['sourcePage']}: “{r['sourceExcerpt']}”")
        else:
            print("  ✗ 오답이에요. 같은 문제에 다시 답할 수 있어요.")
    elif t == "player_damaged":
        print(f"  몬스터 {event['enemySlot'] + 1}의 공격! HP -{event['amount']} → {event['hp']}")
    elif t == "next_enemy":
        print(f"  다음 몬스터 {event['enemySlot'] + 1}이(가) 문제를 냅니다.")
    elif t == "item_used" and "reveal" in event:
        r = event["reveal"]
        print(f"  PASS 사용. 정답은 {r['answerIndex'] + 1}번. {r['explanation']}")
    elif t == "item_used":
        print(f"  회복 +{event['healed']} → HP {event['hp']}")
    elif t == "question_excluded":
        print("  문제 오류로 제외했어요.")
    elif t == "battle_won":
        print(f"  전투 승리! {event['nodeId']} 클리어")
    elif t == "nodes_revealed":
        print(f"  새로 발견: {', '.join(event['nodeIds'])}")
    elif t == "review_started":
        print(f"  {event['nodeId']} 복기를 시작해요 ({event['total']}문제). 틀려도 HP가 줄지 않아요.")
    elif t == "review_answer":
        if event["correct"]:
            r = event["reveal"]
            print(f"  ○ 정답{'(한 번에!)' if event['firstTry'] else ''} 해설: {r['explanation']}")
        else:
            print("  ✗ 오답이에요. 다시 골라 보세요.")
    elif t == "review_completed":
        print(f"  복기 완료! {event['total']}문제 중 {event['firstTry']}문제를 한 번에 맞혔어요.")
    elif t == "review_ended":
        print(f"  복기를 그만했어요 ({event['solved']}/{event['total']}).")
    elif t == "map_ended":
        print({"completed": "  지도 완료!", "user_ended": "  탐험을 종료했어요."}[event["reason"]])
    elif t == "battle_lost":
        print(f"  HP가 0이 되어 {event['nodeId']} 도전에 실패했어요 ({event['failures']}회째). {event['returnedTo']}(으)로 돌아가 HP {event['hp']}로 회복했어요.")


# ------------------------------------------------------------------ simulate
def cmd_simulate(args) -> int:
    overrides = {}
    for item in args.set or []:
        key, _, value = item.partition("=")
        overrides[key] = json.loads(value)
    config = GameConfig(**overrides)
    print(f"설정: HP {config.max_hp}, 오답 피해 {config.wrong_answer_damage}, 회복 {config.recovery_amount}, "
          f"시작 아이템 { {k.value: v for k, v in config.start_inventory.items()} }")
    print(f"지도: 문제 {args.questions}개, 노드당 몬스터 {config.min_enemies_per_node}~{config.max_enemies_per_node}마리, {args.runs}회씩")
    for knowledge in args.knowledge:
        print(simulate(config, knowledge=knowledge, runs=args.runs, questions=args.questions, seed=args.seed).as_row())
    return 0


# ------------------------------------------------------------------ serve
def cmd_serve(args) -> int:
    from .devserver import serve

    print("엔진 확인용 개발 서버를 시작합니다. 이 창을 닫거나 Ctrl+C를 누르면 종료됩니다.")
    serve(host=args.host, port=args.port, open_browser=not args.no_browser)
    return 0


# ------------------------------------------------------------------ check
def cmd_check(args) -> int:
    game_map = _load_map(args.map)
    problems = validate_map(game_map)
    battle = len(game_map.battle_ids)
    print(f"{game_map.title} (난이도 {game_map.difficulty}): 노드 {len(game_map.nodes)}개 (전투 {battle}), "
          f"간선 {len(game_map.edges)}개, 문제 {len(game_map.questions)}개")
    for area in game_map.areas:
        print(f"  {area.id} {area.document_title}: 노드 {len(area.node_ids)}개, 여분 문제 {len(area.spare_question_ids)}개")
    print("검증 통과" if not problems else f"문제 발견: {problems}")
    return 0 if not problems else 1


def main(argv: list[str] | None = None) -> int:
    # Windows에서 출력을 파일로 넘기면 cp949로 인코딩되어 일부 기호가 실패할 수 있다.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(prog="python -m engine", description="Questudy 엔진 개발 도구")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("new", help="AI가 만든 문제 JSON(JSONL)으로 지도 만들기")
    p.add_argument("questions", help="QS-5 형식 문제 파일 (.jsonl 또는 .json)")
    p.add_argument("--title", help="자료 제목 (파일에 없을 때)")
    p.add_argument("--page-count", type=int, help="자료 쪽수 (쪽번호 범위 검사)")
    p.add_argument("--pages", help="쪽별 텍스트 JSON — QS-4 pages.json(.local/materials/<자료ID>/pages.json) 또는 {쪽번호: 텍스트}. 쪽번호·발췌 검사에 쓴다")
    p.add_argument("--skip-invalid", action="store_true", help="잘못된 문제만 빼고 진행")
    p.add_argument("--difficulty", type=int, help=f"지도 난이도 {MIN_DIFFICULTY}~{MAX_DIFFICULTY} (생략하면 물어봄)")
    p.add_argument("--out")
    p.add_argument("--seed", type=int)
    p.set_defaults(func=cmd_new)

    p = sub.add_parser("demo", help="샘플 AI 결과로 데모 지도 생성")
    p.add_argument("--out")
    p.add_argument("--synthetic", type=int, help="가짜 문제 N개로 큰 지도 생성")
    p.add_argument("--difficulty", type=int, default=5, help=f"지도 난이도 {MIN_DIFFICULTY}~{MAX_DIFFICULTY} (기본 5)")
    p.add_argument("--seed", type=int, default=7)
    p.set_defaults(func=cmd_demo)

    p = sub.add_parser("play", help="터미널에서 지도 플레이 (규칙 확인용)")
    p.add_argument("map")
    p.add_argument("--state", help="진행 상태 파일 (기본: 지도 옆 *.state.json)")
    p.add_argument("--new", action="store_true", help="저장된 진행을 무시하고 새로 시작")
    p.set_defaults(func=cmd_play)

    p = sub.add_parser("simulate", help="밸런스 시뮬레이션")
    p.add_argument("--knowledge", type=float, nargs="+", default=[0.5, 0.7, 0.9])
    p.add_argument("--runs", type=int, default=200)
    p.add_argument("--questions", type=int, default=30, help="문제 수 (지도 크기)")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--set", action="append", help="설정 덮어쓰기, 예: --set max_hp=8 --set recovery_amount=3")
    p.set_defaults(func=cmd_simulate)

    p = sub.add_parser("serve", help="브라우저 확인 페이지 실행 (개발용 서버)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8001)
    p.add_argument("--no-browser", action="store_true", help="브라우저를 자동으로 열지 않음")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("check", help="지도 파일 구조 검증")
    p.add_argument("map")
    p.set_defaults(func=cmd_check)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
