"""화면에 보낼 데이터.

`build_snapshot()`은 프론트 목업(`feat/exploration-map`의 frontend/src/types.ts) MapSnapshot과 같은
필드 이름(camelCase)과 구조를 쓴다. 목업에 없는 전투·보상·복기 정보는 `battle`, `reward`, `review` 등에 더했다.
난이도는 지도를 만들 때 고르므로(하·중·상) 목업의 난이도 선택 노드·session.difficulties 대신 `difficulty`를 보낸다.

공개 범위 (기능 명세 F2·F5)
- nodes·edges·area.nodeIds에는 발견한 노드와 그 사이 간선만 넣는다. 미발견 노드의 위치·제목은 보내지 않는다.
  영역 전체 크기는 area.bounds로만 알려 준다 (구름·배경 그리기용).
- 문제 정답·해설·근거는 맞히거나 PASS·오류 제외한 뒤에만 `reveal`로 보낸다.
- 오답 노트(`build_wrong_note`)는 클리어한 노드에서만 볼 수 있다.
"""

from __future__ import annotations

from .models import (
    DIFFICULTY_LABELS,
    MAX_DIFFICULTY,
    EnemyStatus,
    GameMap,
    NodeKind,
    PlayState,
    PlayStatus,
    QuestionOutcome,
)
from .rules import GameRuleError, progress, reachable_nodes, reveal

_END_REASON = {
    PlayStatus.COMPLETED: "completed",
    PlayStatus.ENDED: "user_ended",
}


def _phase(state: PlayState) -> str:
    if state.review:
        return "review"
    if not state.active:
        return "ended"
    if state.battle:
        return "battle"
    if state.pending_reward:
        return "reward"
    return "explore"


def build_snapshot(game_map: GameMap, state: PlayState) -> dict:
    discovered = set(state.discovered)
    completed = set(state.completed)
    reachable = reachable_nodes(game_map, state)
    reachable_set = set(reachable)
    wrong_counts = {n["nodeId"]: len(n["entries"]) for n in _wrong_note_nodes(game_map, state)}

    def node_status(node_id: str) -> str:
        if node_id == state.current_node_id:
            return "current"
        if node_id in completed:
            return "completed"
        if node_id in state.node_failures:
            return "failed"  # 실패 후 아직 클리어하지 못한 노드. 다시 들어갈 수 있는지는 session.reachable로 판단
        if node_id in reachable_set:
            return "available"
        return "locked"

    nodes = []
    for node in game_map.nodes:
        if node.id not in discovered:
            continue
        cleared = node.kind == NodeKind.BATTLE and node.id in completed
        nodes.append(
            {
                "id": node.id,
                "kind": node.kind.value,
                "title": node.title,
                "x": node.x,
                "y": node.y,
                "areaId": node.area_id,
                "sequence": node.sequence,
                "description": node.description,
                "concepts": node.concepts,
                "monsterCount": node.monster_count,
                "enemyKinds": node.enemy_kinds,
                "failures": state.node_failures.get(node.id, 0),
                "depth": node.depth,
                "pages": list(node.pages) if node.pages else None,
                "status": node_status(node.id),
                "cleared": cleared,
                "reviewable": cleared and not state.battle and not state.pending_reward and not state.review,
                "wrongNoteCount": wrong_counts.get(node.id, 0) if cleared else 0,
            }
        )

    areas = []
    for area in game_map.areas:
        areas.append(
            {
                "id": area.id,
                "name": area.name,
                "documentId": area.document_id,
                "fileName": area.file_name,
                "documentTitle": area.document_title,
                "pages": area.page_count,
                "color": area.color,
                "dark": area.dark,
                "light": area.light,
                "dx": area.dx,
                "dy": area.dy,
                "label": list(area.label),
                "bounds": list(area.bounds),
                "nodeIds": [n for n in area.node_ids if n in discovered],
                "progress": _area_progress(game_map, state, area.id),
            }
        )

    edges = [{"from": e.source, "to": e.target} for e in game_map.edges if e.source in discovered and e.target in discovered]

    return {
        "id": game_map.id,
        "title": game_map.title,
        "difficulty": {"level": game_map.difficulty, "max": MAX_DIFFICULTY, "label": DIFFICULTY_LABELS[game_map.difficulty]},
        "world": {"width": game_map.config.world_width, "height": game_map.config.world_height},
        "areas": areas,
        "nodes": nodes,
        "edges": edges,
        "player": {"hp": state.hp, "maxHp": state.max_hp},
        "inventory": {kind.value: count for kind, count in state.inventory.items()},
        "session": {
            "currentNodeId": state.current_node_id,
            "completed": list(state.completed),
            "discovered": [n.id for n in game_map.nodes if n.id in discovered],
            "reachable": reachable,
            "status": "active" if state.active else "ended",
            "phase": _phase(state),
            "endReason": _END_REASON.get(state.status),
            "nodeFailures": dict(state.node_failures),
            "turn": state.turn,
            "revision": state.revision,
        },
        "progress": progress(game_map, state),
        "battle": _battle_view(game_map, state),
        "reward": _reward_view(state),
        "review": _review_view(game_map, state),
        "rules": {
            "recoveryAmount": game_map.config.recovery_amount,
            "wrongAnswerDamage": game_map.config.wrong_answer_damage,
            "hpAfterFailure": game_map.config.hp_after_failure or game_map.config.max_hp,
        },
    }


def _area_progress(game_map: GameMap, state: PlayState, area_id: str) -> dict[str, int]:
    battles = [n.id for n in game_map.nodes if n.area_id == area_id and n.kind == NodeKind.BATTLE]
    return {"completed": len(set(battles) & set(state.completed)), "total": len(battles)}


def _battle_view(game_map: GameMap, state: PlayState) -> dict | None:
    """전투 화면. 문제는 지금 차례인 몬스터(current)의 것만 보낸다.

    enemies[].status: current(지금 문제를 내는 중) / waiting(차례를 기다림, 문제 비공개) /
                      defeated / passed / excluded (이 셋은 reveal로 정답·해설·근거 공개)
    """
    battle = state.battle
    if battle is None:
        return None
    current = battle.current()
    enemies = []
    for enemy in battle.enemies:
        question = game_map.questions[enemy.question_id]
        record = state.records.get(enemy.question_id)
        is_current = current is not None and enemy.slot == current.slot
        status = "current" if is_current else ("waiting" if enemy.status == EnemyStatus.ALIVE else enemy.status.value)
        item = {"slot": enemy.slot, "kind": enemy.kind, "status": status}
        if enemy.status != EnemyStatus.ALIVE:
            item["question"] = {"id": question.id, "question": question.question, "options": question.options}
            item["reveal"] = reveal(question)
            item["outcome"] = record.outcome.value if record else None
        enemies.append(item)
    view = {
        "nodeId": battle.node_id,
        "turn": battle.turn,
        "attempt": battle.attempt,
        "enteredFrom": battle.entered_from,
        "remaining": len(battle.alive()),
        "total": len(battle.enemies),
        "currentSlot": current.slot if current else None,
        "current": None,
        "enemies": enemies,
    }
    if current is not None:
        question = game_map.questions[current.question_id]
        record = state.records.get(current.question_id)
        attempts = record.attempts if record else []
        view["current"] = {
            "slot": current.slot,
            "kind": current.kind,
            "damageIfWrong": current.damage,
            "question": {
                "id": question.id,
                "question": question.question,
                "options": question.options,
                "triedChoices": [c for c in attempts if c != question.answer_index],
            },
        }
    return view


def _review_view(game_map: GameMap, state: PlayState) -> dict | None:
    """복기 화면. 지금 문제와, 이번 복기에서 이미 푼 문제(정답·해설 공개)를 보낸다."""
    review = state.review
    if review is None:
        return None
    qid = review.current()
    question = game_map.questions[qid]
    return {
        "nodeId": review.node_id,
        "index": review.index,
        "total": len(review.question_ids),
        "current": {
            "id": question.id,
            "question": question.question,
            "options": question.options,
            "triedChoices": list(review.tried),
        },
        "solved": [
            {"id": sid, "question": game_map.questions[sid].question, "options": game_map.questions[sid].options,
             "reveal": reveal(game_map.questions[sid])}
            for sid in review.solved
        ],
    }


def _reward_view(state: PlayState) -> dict | None:
    offer = state.pending_reward
    if offer is None:
        return None
    return {
        "nodeId": offer.node_id,
        "options": [{"index": i, "item": o.item.value, "quantity": o.quantity} for i, o in enumerate(offer.options)],
    }


# --------------------------------------------------------------------------- 오답 노트
def _wrong_note_nodes(game_map: GameMap, state: PlayState, only: str | None = None) -> list[dict]:
    review_wrong: dict[str, list[int]] = {}
    review_count: dict[str, int] = {}
    for entry in state.review_log:
        review_count[entry.question_id] = review_count.get(entry.question_id, 0) + 1
        for choice in entry.attempts[:-1]:
            seen = review_wrong.setdefault(entry.question_id, [])
            if choice not in seen:
                seen.append(choice)

    result = []
    for node in game_map.nodes:
        if node.kind != NodeKind.BATTLE or node.id not in state.completed or (only and node.id != only):
            continue
        entries = []
        for qid in node.question_ids:
            question = game_map.questions[qid]
            record = state.records.get(qid)
            if record is None or record.outcome == QuestionOutcome.EXCLUDED:
                continue
            wrong = [c for c in record.attempts if c != question.answer_index]
            again = review_wrong.get(qid, [])
            if not wrong and not again and record.outcome != QuestionOutcome.PASSED:
                continue
            entries.append(
                {
                    "questionId": qid,
                    "question": question.question,
                    "options": question.options,
                    "outcome": record.outcome.value,
                    "wrongChoices": wrong,
                    "reviewWrongChoices": again,
                    "reviewCount": review_count.get(qid, 0),
                    "reveal": reveal(question),
                }
            )
        result.append({"nodeId": node.id, "title": node.title, "entries": entries})
    return result


def build_wrong_note(game_map: GameMap, state: PlayState, node_id: str | None = None) -> dict:
    """오답 노트. 클리어한 노드에서 틀렸던 문제(전투 오답·PASS·복기 오답)를 정답·해설·근거와 함께 보여 준다.

    node_id를 주면 그 노드만, 생략하면 클리어한 모든 노드를 모은다. 클리어하지 않은 노드는 볼 수 없다
    (아직 풀어야 할 문제의 정답이 드러나므로). 종료한 지도에서도 볼 수 있다.
    """
    if node_id is not None:
        if not game_map.has_node(node_id):
            raise GameRuleError("unknown_node", "존재하지 않는 노드예요.")
        if node_id not in state.completed or game_map.node(node_id).kind != NodeKind.BATTLE:
            raise GameRuleError("not_cleared", "오답 노트는 클리어한 노드에서 볼 수 있어요.")
    nodes = _wrong_note_nodes(game_map, state, only=node_id)
    return {"mapId": game_map.id, "nodeId": node_id, "total": sum(len(n["entries"]) for n in nodes), "nodes": nodes}


# --------------------------------------------------------------------------- 결과
def build_result(game_map: GameMap, state: PlayState) -> dict:
    """결과 화면·아카이브용 요약. 진행 중에도 호출할 수 있다.

    문제별 결과: first_try_correct / retry_correct / passed / excluded / unresolved.
    발견하지 않은 노드는 문제 내용 없이 문제 수만 보낸다. 미해결 문제는 정답을 공개하지 않는다.
    단일 점수·정답률은 명세상 보류이므로 계산하지 않고 개수만 센다.
    """
    counts = {o.value: 0 for o in QuestionOutcome}
    review_count: dict[str, int] = {}
    for entry in state.review_log:
        review_count[entry.question_id] = review_count.get(entry.question_id, 0) + 1
    nodes = []
    for node in game_map.nodes:
        if node.kind != NodeKind.BATTLE:
            continue
        if node.id in state.completed:
            status = "cleared"
        elif node.id in state.node_failures:
            status = "failed"
        elif node.id in state.discovered:
            status = "not_cleared"
        else:
            status = "undiscovered"
        questions = []
        for qid in node.question_ids:
            record = state.records.get(qid)
            outcome = record.outcome if record else QuestionOutcome.UNRESOLVED
            counts[outcome.value] += 1
            if status == "undiscovered":
                continue
            question = game_map.questions[qid]
            entry = {
                "id": qid,
                "question": question.question,
                "options": question.options,
                "outcome": outcome.value,
                "attempts": list(record.attempts) if record else [],
                "wrongChoices": [c for c in (record.attempts if record else []) if c != question.answer_index],
                "reviewCount": review_count.get(qid, 0),
            }
            if record and record.exclude_reason:
                entry["excludeReason"] = record.exclude_reason
            if outcome != QuestionOutcome.UNRESOLVED:
                entry["reveal"] = reveal(question)
            questions.append(entry)
        nodes.append(
            {
                "id": node.id,
                "title": node.title,
                "areaId": node.area_id,
                "status": status,
                "failures": state.node_failures.get(node.id, 0),
                "pages": list(node.pages) if node.pages else None,
                "questionCount": len(node.question_ids),
                "questions": questions,
            }
        )
    return {
        "mapId": game_map.id,
        "title": game_map.title,
        "difficulty": game_map.difficulty,
        "status": state.status.value,
        "endReason": _END_REASON.get(state.status),
        "progress": progress(game_map, state),
        "player": {"hp": state.hp, "maxHp": state.max_hp},
        "inventory": {kind.value: count for kind, count in state.inventory.items()},
        "turns": state.turn,
        "nodeFailures": sum(state.node_failures.values()),
        "reviews": len(state.review_log),
        "outcomes": counts,
        "nodes": nodes,
    }
