# Questudy 엔진 (게임 시스템)

`engine/`은 AI가 만든 문제 데이터를 받아 지도를 만들고 게임 규칙을 판정하는 Python 패키지다. 문제 생성(AI, QS-6)과 PDF 업로드·추출(QS-4, `backend/materials.py`)은 다른 담당이 맡는다. 엔진은 그 결과인 **문제 JSON(QS-5 형식)** 만 입력으로 받는다. 판정(정답·피해·입장 허용·진행도·보상)은 모두 엔진이 하고, 화면은 돌려받은 상태를 표시한다 (CONTRIBUTING 연결 원칙). `backend/`·`frontend/` 파일은 수정하지 않았고, 문제 검사는 `backend/question_validator.py`(QS-5)의 함수를 그대로 불러 같은 규칙으로 판정한다.

| 모듈 | 내용 | 관련 이슈 |
| --- | --- | --- |
| `engine/questions.py` | AI 결과 JSON 읽기·검사(QS-5 함수 재사용)·자료별 묶음 | QS-5 연결 |
| `engine/game` | 지도 생성(난이도 1~10)·연결성 검증·좌표 배치, 이동·공개·진행도, 순차 턴제 전투, 아이템·보상, 복기 모드·오답 노트, 종료 결과, 화면용 상태 | QS-12, QS-13, QS-14, QS-18, F7, 기능 명세 6.3 |
| `engine/game/simulate.py` | 밸런스 시뮬레이션 | 기능 명세 6절 |
| `engine/devserver.py`, `engine/devpage.html` | 브라우저 확인용 개발 서버(포트 8001)와 플레이 페이지. 제출용 API·화면이 아니다 | 확인용 |
| `engine/testgen.py` | PDF 원문으로 테스트용 빈칸 문제 만들기 (AI 아님). AI 문제 생성이 연결되기 전 확인 페이지에서 내 PDF로 흐름을 시험하는 용도 | 확인용 |
| `engine/samples` | AI 결과 예시 `sample_questions.jsonl`(24문제)과 근거 자료 `sample_pages.json`. 직접 작성한 공유 가능 자료 | 테스트·데모 |

## 실행

저장소 루트에서 실행한다. 처음이거나 `pull`로 의존성이 바뀌었으면 먼저 `uv sync --locked`를 실행한다. 결과는 Git에서 제외된 `.local/engine/`에 저장된다.

브라우저로 확인할 때는 루트의 `dev-engine.bat`를 더블클릭하거나 `serve` 명령을 실행한다. <http://127.0.0.1:8001>이 열리며 `샘플 지도 만들기`, `AI 결과 JSON 올리기`, `예시 JSON 받기`를 쓸 수 있다. 지도를 만들 때마다 난이도(1~10)를 고르는 창이 뜬다. API 규격은 <http://127.0.0.1:8001/docs>에 있다. 지도와 진행 상태는 `.local/engine/server/`에 저장되어 서버를 다시 켜도 이어진다. 백엔드(8000)와 포트가 달라 함께 켜 둘 수 있다.

```sh
uv run --locked python -m engine serve                              # 브라우저 확인 페이지 (dev-engine.bat과 같음)
uv run --locked python -m engine new 문제.jsonl --difficulty 6      # AI 결과로 지도 만들기 (난이도 생략 시 물어봄)
uv run --locked python -m engine new 문제.jsonl --difficulty 6 --pages .local/materials/<자료ID>/pages.json   # QS-4 자료로 쪽번호·발췌 검사
uv run --locked python -m engine demo                               # 샘플 AI 결과로 지도 만들기 (--difficulty, 기본 5)
uv run --locked python -m engine play .local/engine/demo/map.json   # 터미널에서 규칙 확인 (복기 review, 오답 노트 note, 나가기·이어하기)
uv run --locked python -m engine simulate --knowledge 0.3 0.5 0.7 0.9   # 밸런스 비교 (--set max_hp=8 등)
uv run --locked python -m engine check 지도.json                     # 지도 구조 검증
uv run --locked python -m pytest engine/tests                       # 엔진 테스트
```

`pyproject.toml`의 `testpaths`가 `backend/tests`만 가리키므로 엔진 테스트는 경로를 지정해 실행한다.

`--pages`는 QS-4가 저장한 `pages.json`(`pages`가 `{page_number, text}` 목록), `{"pages": {"1": "…"}}`, `{"1": "…"}` 모양을 받는다. QS-4 파일이면 쪽수도 함께 읽는다.

## PDF로 시험해 보기 (테스트 문제, AI 아님)

확인 페이지의 `PDF 올리기`로 PDF를 1~5개 올리면 QS-4와 같은 코드(`backend.materials`의 `POST /api/materials/batch`)로 **올린 순서대로 합쳐 자료 하나**로 저장·텍스트 추출을 한다 (실제 서비스와 같은 방식). 화면에는 파일별로 합친 자료의 몇 쪽에 해당하는지, 추출 상태, 자료 ID가 나온다. `테스트 문제로 지도 만들기`를 누르고 난이도를 고르면 `engine/testgen.py`가 원문 문장의 명사 하나를 빈칸으로 바꾼 문제를 최대 36개 만들고(`[테스트]` 표시), 영역 하나짜리 지도를 연다. 근거 쪽번호·발췌가 원문 그대로라 AI 결과 JSON과 같은 QS-5 검사·발췌 대조를 통과한다.

- 흐름(업로드 → 지도 → 전투 → 해설·근거 → 복기·오답 노트)을 확인하는 용도이며, 문제의 학습 품질은 보장하지 않는다. 명사는 형태소 분석 없이 조사 붙은 낱말로 어림한다.
- 스캔본처럼 글자를 읽을 수 없는 PDF만 올리면 `not_enough_text`로 안내한다.
- AI 결과 JSON을 받으면 `document_id`에 화면에 나온 자료 ID를, `source_page`에 **합친 자료의 쪽번호**를 쓰고 `AI 결과 JSON 올리기`로 올리면 쪽번호·발췌가 자동 검사된다. 파일 안의 쪽번호(두 번째 파일의 1쪽 등)를 쓰면 다른 쪽과 대조되어 거절된다.
- 개발 서버는 백엔드의 `/api/materials` 라우터를 그대로 붙여 쓰며, 저장 위치(`.local/materials`)도 백엔드와 같다. 테스트 지도는 `POST /api/engine/maps/from-pdfs`(`{"materials": [{"material_id", "title"}], "difficulty"}`)로 만든다. 서버를 켠 뒤 코드가 바뀌었다면 서버를 다시 켜야 새 경로가 생긴다 (예전 서버에서는 404).

## AI 결과 JSON 형식 (AI 담당자용)

문제 하나는 QS-5(`backend/question_validator.py`) 규격 그대로다. QS-5 검사를 통과하는 JSONL이면 엔진도 받는다. 예시는 `engine/samples/sample_questions.jsonl` 또는 확인 페이지의 `예시 JSON 받기`.

```json
{"id": "sample-os-easy-001", "document_id": "sample-os", "difficulty": "하", "question": "…", "options": ["…", "…", "…", "…"], "answer_index": 3, "explanation": "…", "source_page": 1, "source_excerpt": "…", "concept": "프로세스"}
```

| 필드 | 규칙 |
| --- | --- |
| `id` | 문자열. 전체 입력에서 중복 금지 |
| `document_id` | 자료 ID. QS-4로 올린 자료면 `material_id` (UUID 문자열) |
| `difficulty` | QS-5 규칙(`하` / `중` / `상`)대로 검사만 한다. 지도 난이도와는 별개이며 게임은 이 값을 쓰지 않는다 |
| `question`, `explanation`, `source_excerpt` | 빈 문자열 금지 |
| `options` | 문자열 2개 이상. 화면은 4개 기준으로 만들었다 |
| `answer_index` | 정답 보기 위치, 0부터 |
| `source_page` | 근거 쪽번호, 1부터. 자료 쪽수를 모를 때도 1 이상인지는 검사한다 |
| `concept` (선택) | 핵심 개념 2~15자. 있으면 지도 노드 제목이 되고, 없으면 `3–4쪽 도전`처럼 표시된다. 없으면 필드를 빼고, 넣으려면 빈 문자열이 아닌 문자열로 넣는다 (`null` 불가) |

- **받는 모양:** JSONL 텍스트(한 줄에 문제 하나), JSON 배열, `{"document_id", "title", "file_name", "page_count", "difficulty_level", "questions": [...]}` 객체, 여러 자료면 `{"documents": [위 객체, ...]}`. `document_id`가 다른 문제는 자료별로 나뉘어 지도 영역이 따로 생긴다.
- **지도 난이도 (팀 결정 2026-11-29):** 사용자가 지도를 만들 때 1~10 중에서 고른다. `generate_map(sets, difficulty=7)`로 넘긴다. AI가 사용자가 고른 난이도에 맞춰 문제를 만들었다면 객체에 `"difficulty_level": 7`을 넣어 함께 보내도 된다(직접 넘긴 값이 우선). 난이도가 없으면 `difficulty_required`로 지도를 만들지 않는다. 엔진은 이 값을 지도에 저장하고 화면·결과에 보여 주기만 한다. 문제 난이도를 실제로 조절하는 것은 AI 담당 몫이다.
- **자료 정보 필드:** 감싼 객체의 `document_id`·`title`·`file_name`은 문자열, `page_count`는 1 이상의 정수, `difficulty_level`은 1~10 정수여야 한다. 넣지 않으면 기본값을 쓰지만, 넣었다면 형식이 맞아야 한다 (`null`도 거절). 자료 정보 오류는 `skip_invalid`여도 지도를 만들지 않는다.
- **검사:** 문제마다 QS-5의 필수 필드·자료형·빈 값·난이도·정답 인덱스 검사를 실행하고, ID 중복·문서 ID 일치를 확인한다. 쪽수와 쪽별 텍스트를 알면 QS-5의 쪽번호 범위·발췌 일치 검사도 한다. 개발 서버는 `document_id`가 QS-4 자료면 `backend.materials.load_material()`로 자동으로 찾아 쓴다. 문제 하나라도 걸리면 지도를 만들지 않고 **모든 사유를 위치·문제 ID와 함께** 돌려준다(`QuestionDataError.issues`, HTTP 422). `skip_invalid=True`면 걸린 문제만 빼고 만든다.
- **필요한 문제 수:** 자료마다 2개 이상. 노드당 몬스터 2~3마리이고 몬스터 한 마리가 문제 하나를 쓴다. 전투 노드는 약 n/2.5개(최소 1, 최대 12)이며, 노드 수가 상한에 걸리지 않으면 문제를 **모두** 쓴다. 예: 2~3문제면 전투 노드 1개, 24문제면 10개, 30문제 이상이면 12개. 상한을 넘는 문제는 지도에 여분(`spare_question_ids`)으로 저장해 둔다. 같은 문제를 두 번 쓰지 않는다.
- **순서:** `source_page` 순으로 정렬해 중앙에 가까운 노드부터 배정한다. 파일 안의 순서는 상관없다.

## 백엔드 연결 예시

엔진은 저장하지 않는다. 백엔드는 `GameMap`(생성 후 불변)과 `PlayState`(행동마다 통째로 저장)를 따로 저장한다. 판정과 피해 계산은 한 행동 안에서 끝나므로 행동 결과를 저장하면 그것이 '마지막 완료 턴'이다. 아래는 예시이며 `backend/main.py`에는 추가하지 않았다. 실제로 돌아가는 연결 예는 `engine/devserver.py`에 있다.

```python
from fastapi import HTTPException
from backend.materials import load_material
from engine.questions import load_question_sets, QuestionDataError
from engine.game import (GameMap, PlayState, GameRuleError, MapGenerationError,
                         generate_map, new_play_state, apply_action, build_snapshot, build_result)

# 1) AI 결과 → 지도 (QS-6 결과를 받은 뒤)
_, material = load_material(material_id)
try:
    sets = load_question_sets(ai_jsonl_text, page_count=material.page_count,
                              page_texts={p.page_number: p.text for p in material.pages})
    game_map = generate_map(sets, difficulty=chosen_level)   # 사용자가 고른 1~10
except (QuestionDataError, MapGenerationError) as e:
    raise HTTPException(422, e.to_dict())
save(map=game_map.model_dump(mode="json"), state=new_play_state(game_map).model_dump(mode="json"))

# 2) 플레이: 요청 본문을 그대로 넘긴다
game_map, state = GameMap.model_validate(map_json), PlayState.model_validate(state_json)
try:
    outcome = apply_action(game_map, state, request_body)   # 형식 오류는 pydantic ValidationError(422)
except GameRuleError as e:
    raise HTTPException(409, e.to_dict())                   # 상태는 바뀌지 않는다
save(state=outcome.state.model_dump(mode="json"))
return {"snapshot": build_snapshot(game_map, outcome.state), "events": outcome.events}

# 3) 결과·아카이브 (F7), 오답 노트 (클리어한 노드)
build_result(game_map, state)
build_wrong_note(game_map, state, node_id)     # node_id 생략 시 클리어한 모든 노드. 미클리어 노드는 GameRuleError(not_cleared)
```

## 전투 진행 (팀 결정 2026-11-29)

몬스터가 한 마리씩 차례로 문제를 낸다. 화면에는 지금 차례인 몬스터의 문제만 보낸다.

1. 지금 몬스터가 문제를 낸다.
2. 정답이면 그 몬스터를 처치하고 정답·해설·근거를 공개한 뒤, 다음 몬스터가 문제를 낸다.
3. 오답이면 플레이어 HP가 1 줄고, 같은 몬스터가 같은 문제를 다시 낸다(이미 고른 오답은 다시 고를 수 없다). 정답에는 피해가 없고, 다른 몬스터의 반격도 없다.
4. 모든 몬스터가 없어지면 승리: 노드 클리어, 다음 노드 공개, 보상 선택.
5. HP가 0이 되면 그 노드만 실패한다. 들어오기 직전 위치로 돌아가 HP를 회복하고, 지도는 계속된다. 다시 들어가면 아직 못 푼 몬스터부터 다시 나온다.

PASS와 문제 오류 신고는 지금 몬스터에 적용되어 다음 몬스터로 넘어가며, 턴을 쓰지 않고 피해도 없다. 노드당 몬스터는 2~3마리다 (팀 결정 2026-11-29).

## 복기 모드·오답 노트 (기능 명세 6.3, 팀 결정 2026-11-29)

- **복기:** 클리어한 전투 노드에 다시 들어가 그 노드의 문제를 처음부터 차례로 다시 푼다(`start_review`). 진행 중인 지도에서는 그 노드로 이동해서 시작하고, 종료·완료한 지도에서도 할 수 있다. 틀리면 같은 문제를 다시 고르고, 맞히면 정답·해설·근거를 보여 준 뒤 다음 문제로 넘어간다. 마지막 문제를 맞히면 `review_completed`로 끝나고, `end_review`로 언제든 그만둘 수 있다.
- 복기는 연습이다: HP가 줄지 않고 아이템·보상이 없으며 지도 진행과 문제별 결과(첫 도전 기록)를 바꾸지 않는다. 복기에서 푼 기록은 `PlayState.review_log`에 따로 남는다. 오류로 제외한 문제는 복기에서 뺀다. 복기 중에는 이동·아이템·보상·탐험 종료를 막는다(`in_review`).
- **오답 노트:** 클리어한 노드에서 볼 수 있다(`build_wrong_note`, 개발 서버 `GET /api/engine/maps/{id}/wrong-note?node_id=`). 전투에서 틀렸던 문제(고른 오답 `wrongChoices`), PASS한 문제, 복기에서 틀린 문제(`reviewWrongChoices`)를 정답·해설·근거와 함께 모은다. 한 번에 맞혔고 복기에서도 틀린 적 없는 문제와 오류로 제외한 문제는 빠진다. 아직 클리어하지 않은 노드는 정답이 드러나므로 볼 수 없다.

## 화면 연결 형식

`build_snapshot()`은 `feat/exploration-map` 목업의 `MapSnapshot`(frontend/src/types.ts)과 같은 필드 이름·구조를 쓰고, 목업에 없는 정보만 덧붙였다.

| 목업 필드 | 엔진 값 | 덧붙인 필드 |
| --- | --- | --- |
| `nodes[]` | `kind`: start / battle (난이도 선택 노드 `gate`는 없앴다), `monsterCount` 2~3, 좌표는 `world` 2400×1800 기준, 출발점은 중앙 | `status`(current / completed / available / locked / failed), `failures`, `depth`, `pages`, `cleared`, `reviewable`(지금 복기 시작 가능), `wrongNoteCount` |
| `areas[]` | 자료 하나당 한 영역, 색상은 목업 순서 | `bounds`(영역 전체 사각형), `progress` |
| `session` | 목업의 `difficulties`는 없앴다 (지도 난이도는 최상위 `difficulty`) | `phase`(explore / battle / reward / review / ended), `endReason`(completed / user_ended), `nodeFailures`, `turn`, `revision` |
| `inventory` | `recovery`, `pass` | |
| | | `difficulty`(`level` 1~10, `max` 10), `battle`, `reward`(보상 후보), `review`, `rules`(`wrongAnswerDamage`, `recoveryAmount`, `hpAfterFailure`) |

`battle`:

| 필드 | 뜻 |
| --- | --- |
| `currentSlot`, `current` | 지금 문제를 내는 몬스터와 그 문제(`question`, `options`, 이미 고른 오답 `triedChoices`), `damageIfWrong` |
| `enemies[]` | 몬스터 순서와 상태: `current` / `waiting`(차례 대기, 문제 비공개) / `defeated` / `passed` / `excluded`. 끝난 몬스터는 `question`·`reveal`(정답·해설·근거)·`outcome` 포함 |
| `remaining`, `total`, `attempt`, `enteredFrom` | 남은 몬스터 수, 전체 수(2~3), 도전 회차, 들어온 노드 |

`review`: `nodeId`, `index`(지금 몇 번째, 0부터), `total`, `current`(`id`, `question`, `options`, 이번 복기에서 고른 오답 `triedChoices` — 정답은 보내지 않음), `solved[]`(이번 복기에서 맞힌 문제와 `reveal`).

- 목업과 달리 **미발견 노드와 그 간선은 보내지 않는다** (기능 명세 F2). 구름·배경은 `areas[].bounds`로 그린다.
- 정답·해설·근거는 맞히거나 PASS·오류 제외한 뒤에만 `reveal`로 보낸다. 차례를 기다리는 몬스터의 문제도 보내지 않는다.
- 목업의 `completeBattle`은 실제 답안 행동(`answer`)으로, `endPreview`는 `end_exploration`으로 바뀐다.
- **마지막 문제의 피드백:** 마지막 몬스터를 맞히거나 PASS·오류 제외하면 같은 응답에서 전투가 끝나므로 응답의 `snapshot.battle`은 `null`이고, 그 문제의 정답·해설·근거는 이벤트(`answer_judged`·`item_used`·`question_excluded`의 `reveal`)에만 있다. 화면은 보상·결과로 넘어가기 전에 이 `reveal`을 보여 줘야 한다 (기능 명세 F4). 복기의 마지막 문제도 같다 (`review_answer`의 `reveal` 다음 `review_completed`). 확인 페이지는 직전 화면의 문제와 이 이벤트로 요약 카드를 만든다 (`devpage.html`의 `buildRecap`). 결과(`build_result`)와 오답 노트에서도 해결한 문제의 `reveal`을 다시 볼 수 있다.

행동(요청 본문). `enemy_slot`은 생략하며, 넣으면 지금 차례인 몬스터인지 확인한다(오래된 화면에서 보낸 요청 방지).

```json
{"type": "move", "node_id": "a1-2"}
{"type": "answer", "choice_index": 2}
{"type": "use_item", "item": "recovery"}
{"type": "use_item", "item": "pass"}
{"type": "exclude_question", "reason": "보기 2와 3이 모두 맞음"}
{"type": "claim_reward", "option_index": 0}
{"type": "start_review", "node_id": "a1-2"}
{"type": "end_review"}
{"type": "end_exploration"}
```

복기 중의 `answer`는 복기 문제에 대한 답으로 처리한다.

이벤트(애니메이션·피드백용, 순서대로): `moved`, `nodes_revealed`, `battle_started`(`currentSlot`, `attempt`), `answer_judged`(오답이면 정답 없이 `correct: false`), `enemy_defeated`, `next_enemy`(`enemySlot` — 다음 몬스터 출제), `player_damaged`(`amount`, `hp`, `enemySlot`), `item_used`, `question_excluded`, `battle_won`, `battle_lost`(`nodeId`, `failures`, `returnedTo`, `hp`), `hp_recovered`, `reward_offered`, `reward_claimed`, `map_completed`, `map_ended`(reason: completed / user_ended), `review_started`(`total`), `review_answer`(`correct`, 맞히면 `firstTry`·`reveal`), `review_next`, `review_completed`(`total`, `firstTry`), `review_ended`(`solved`, `total`).

규칙 오류 코드: `map_ended`, `in_battle`, `reward_pending`, `not_in_battle`, `in_review`, `not_in_review`, `not_cleared`, `no_review_questions`, `unknown_node`, `node_hidden`, `not_reachable`, `not_current_enemy`, `no_enemy`, `invalid_choice`, `choice_already_tried`, `no_item`, `hp_full`, `no_reward`, `invalid_reward`, `map_mismatch`. 메시지는 화면에 바로 쓸 수 있는 한국어다.

## 지도 생성 규칙

- 중앙 출발점에서 자료마다 다른 방향으로 영역이 펼쳐지고, 영역끼리는 출발점으로만 이어진다. 영역 입구는 전투 노드 하나다 (`a1-1`). 지도 안에서 난이도를 고르는 노드는 없다.
- 전투 노드는 깊이별로 1~3개씩 놓이고, 이웃한 층은 엇갈리지 않는 간선으로 이어진다. 모든 노드에 앞층 부모와 뒤층 자식이 있어 고립 노드가 없으며 분기·합류가 생긴다. `validate_map()`이 출발점 도달성, 영역 간 연결 금지, 노드당 몬스터 수(2~3)와 배정 문제 수 일치, 문제 중복 배치 등을 검사한다.
- 전투 노드 수는 문제 수에 맞춘다. 최소 구성(전투 노드 1개, 몬스터 2마리)도 못 만들면 `insufficient_questions`로 중단한다.
- 문제를 페이지 순으로 안쪽 노드부터 배정한다. 노드 제목은 첫 문제의 `concept`다.

## 수치 (임시값)와 시뮬레이션

설정은 `engine/game/config.py`의 `GameConfig`에 모았다. 지도는 생성 당시 설정을 함께 저장하므로 기본값을 바꿔도 진행 중인 지도의 규칙은 바뀌지 않는다.

| 항목 | 현재 값 | 구분 |
| --- | --- | --- |
| 노드당 몬스터 | 2~3 (문제를 모두 쓰도록 배분, 노드 상한에 걸리면 평균 2.5) | 팀 결정 2026-11-29 |
| 지도 난이도 | 1~10, 지도 생성 때 선택 | 팀 결정 2026-11-29 |
| 최대 HP / 시작 HP | 5 / 5 (하트 5개) | 임시 |
| 오답 피해 | 1 (`wrong_answer_damage`) | 팀 결정 |
| 회복 소모품 회복량 | 2 | 임시 |
| HP 0 이후 회복 | 최대 HP까지 (`hp_after_failure`) | 임시 |
| 시작 아이템 | 회복 1, PASS 1 | 임시 |
| 보상 | 후보 2개 중 1개 선택. 회복×1, PASS×1, 회복×2, PASS×2를 가중치 4:3:1:1로 뽑음 (회복이 매번 나오지는 않음) | 선택 방식 확정, 구성 임시 |
| 지도 크기 | 영역당 전투 노드 1~12, 전체 최대 40 | 임시 |
| 클리어 자동 회복 | 0 (`clear_recovery`) | 재논의 |

시뮬레이션 (30문제 → 전투 노드 12개·몬스터 30마리 지도, 정답을 알 확률별 400회, 모르면 찍기, 쓰러질 상황이면 회복·PASS 사용, 실패하면 같은 노드 재도전). HP 0이 되어도 지도가 끝나지 않으므로 모두 완주하며, 비교 지표는 **노드 실패를 한 번 이상 겪은 비율**이다. 노드당 몬스터를 2~3마리로 늘린 뒤 다시 돌렸다.

| 설정 | 정답률 30% | 50% | 70% | 90% |
| --- | --- | --- | --- | --- |
| **HP 5, 회복 2 (현재 값), 30문제** | 62% | 18% | 2% | 0% |
| HP 5, 회복 2, 24문제(샘플 크기, 노드 10개) | 42% | 12% | 3% | 0% |

몬스터가 늘어 노드 하나에서 틀릴 수 있는 횟수도 늘었으므로, 이전(몬스터 1~3마리, 30%일 때 26%)보다 실패가 잦다. 잘 아는 학생(70% 이상)은 거의 실패하지 않고 모르는 학생은 실패를 겪는 정도라 현재 값을 유지했다. 오답 하나의 피해가 1이라 HP 10이면 HP가 0이 되는 일이 거의 없어 체력이 의미를 잃는다. 실패의 대가(HP 전체 회복, 해결한 문제 유지)가 작아서 긴장감이 더 필요하면 시작 아이템을 줄이거나 `hp_after_failure`를 낮춘다. 가상 플레이어 결과이므로 실제 플레이 감각으로 다시 확인한다.

## 구현에서 정한 사항 (팀 확인 필요)

명세에 없거나 미정이어서 구현 중 정한 동작이다. 바꾸려면 `engine/game/rules.py`에서 해당 부분만 고치면 된다.

1. 몬스터 출제 순서는 노드에 배정된 순서(쪽번호 순)다. 플레이어가 몬스터를 고르지 않는다.
2. 이미 틀린 보기를 다시 고르면 턴을 쓰지 않고 거절한다 (`choice_already_tried`). 화면도 그 보기를 비활성화하면 판정이 일치한다.
3. 회복은 전투 중과 지도 이동 중 모두 쓸 수 있고, PASS는 전투 중에만 쓸 수 있다. 최대 HP에서는 회복을 쓸 수 없다.
4. 전투 중에는 다른 노드로 이동할 수 없다. '나가기'는 저장만 하므로 이어 하면 같은 몬스터의 문제로 돌아온다.
5. 보상이 제시되면 고르기 전까지 이동·아이템 사용을 막는다. 보상 후보는 지도 시드로 정해져 나갔다 들어와도 바뀌지 않는다.
6. PASS뿐 아니라 문제 오류 제외 직후에도 정답·해설·근거를 공개한다. 오류 제외 횟수는 제한하지 않는다 (결과에 따로 기록된다).
7. 마지막 전투 노드를 클리어하면 보상 없이 지도 완료로 끝난다.
8. '탐험 종료'는 전투 중에도 할 수 있고, 진행 중이던 노드는 미클리어로 남는다.
9. 결과에서 미해결 문제의 정답은 공개하지 않는다 (아카이브 재플레이 방식 미정). 발견하지 않은 노드는 문제 내용 없이 문제 수만 보낸다.
10. 노드는 앞 노드(부모)를 클리어해야 열리고, 클리어하면 자식 노드만 공개된다 (목업과 같음).
11. HP 0으로 실패하면 그 노드에 들어오기 직전 위치로 돌아가고 HP는 최대치로 회복한다. 아이템은 돌려받지 않는다. 다시 들어가면 아직 못 푼 몬스터만 나오며, 실패 전에 맞히거나 PASS·제외한 문제는 결과가 확정된다. 실패 횟수는 노드별로 기록한다.
12. 복기는 HP·아이템·보상·진행 기록에 영향이 없는 연습이다. 복기 결과로 문제별 결과(한 번에 정답 등)를 고치지 않는다. 오류로 제외한 문제는 복기에서 뺀다.
13. 오답 노트에는 전투 오답, PASS한 문제, 복기 오답을 넣고, 오류로 제외한 문제는 넣지 않는다.
14. 지도 난이도(1~10)는 저장·표시만 하고 전투 규칙(HP·피해·몬스터 수)은 바꾸지 않는다. 난이도별로 규칙을 바꿀지는 팀 결정이 필요하다.

## 명세 문서 간 차이

10월 수행계획서와 기능 명세가 다른 부분은 AGENTS.md에 따라 기능 명세를 기준으로 구현했다. 전투 순서·피해·HP 소진·몬스터 수·난이도 선택 방식은 2026-11-29 팀 결정을 따른다 (`docs/functional-spec.md`의 F3 난이도 결정 노드 등에는 아직 반영되지 않았다).

| 항목 | 수행계획서 | 기능 명세 | 구현 |
| --- | --- | --- | --- |
| 노드당 적 | 2~4개체 | 1~3개체 | 2~3마리 (팀 결정) |
| 공격 대상 | 플레이어가 선택 | 플레이어가 선택 | 몬스터가 차례로 출제 (팀 결정) |
| 피해 | 오답 시 적의 턴 | 답안 제출 후 생존한 적 모두 반격 | 오답 시 HP -1, 반격 없음 (팀 결정) |
| HP 소진 | 해당 노드 도전 종료 | 노드 실패 + 지도 전체 종료·아카이빙 | 해당 노드만 실패, 지도 계속 (팀 결정) |
| 지도 분기 | 챕터 자동 분류 | 자료별 영역 | 자료별 영역 |
| 난이도 | — | 난이도 결정 노드에서 상·중·하 선택 (F3) | 지도 생성 때 1~10 선택, 결정 노드 없음 (팀 결정) |
| 복기·오답 노트 | 포함 | 6.3 | 구현 (클리어한 노드) |
| 점수·통계·고급 설정 | 포함 | 보류·초기 제외 | 미구현 (문제별 시도 기록은 남겨 두어 추후 사용 가능) |

## 검증 상태

| 확인한 것 | 방법 |
| --- | --- |
| JSON 입력 검사(잘못된 값 전수 대입 포함)·지도 생성·전투 규칙·복기·오답 노트·화면 상태·결과·개발 서버·CLI (테스트 전체는 `pytest engine/tests`, 백엔드 테스트도 그대로 통과) | `uv.lock`과 같은 버전(Python 3.12, pydantic 2.14.3, pypdf 7.1.1)에서 실행 |
| 샘플 AI 결과가 QS-5 `validate_questions()`를 통과 | 테스트에서 팀원의 검증 함수를 직접 호출 |
| QS-4로 저장한 자료(`tests/fixtures/cache-text.pdf`)의 쪽 텍스트로 발췌 대조 | 테스트에서 `backend.materials.store_material()`로 저장 후 개발 서버에 JSON 업로드 |
| 확인 페이지: 난이도 선택 창 → 순차 전투 → 마지막 문제 피드백(정답·PASS) → 보상 → 오답 노트 → 복기 완료 요약 → 탐험 종료 후 복기·오답 노트, 문제 2개 지도 완주 | 개발 서버를 띄우고 헤드리스 Chrome으로 클릭 조작·화면 캡처 |
| `engine new --pages`에 QS-4 `pages.json` 전달 | 테스트에서 `store_material()`로 PDF를 저장한 뒤 CLI 실행 |

아직 확인하지 않은 것: 실제 AI가 만든 문제 파일, 제출용 화면 연결.
