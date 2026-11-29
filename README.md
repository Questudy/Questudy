# Questudy

사용자가 올린 학습 자료로 문제를 생성하고, 문제 풀이를 전투와 지도 탐험으로 연결하는 로컬 웹 기반 학습 서비스.

## 목표와 현재 단계

사용자가 올린 학습 자료로 문제를 생성하고, 중앙 출발점에서 전방위 360° 타원형 연결망으로 확장되는 탐험 지도와 턴제 전투로 학습을 진행한다. 첫 구현은 PDF 한 개로 문제 생성부터 전투 노드 하나와 결과 확인까지 연결한다. 현재 FastAPI와 Swagger UI에서 PDF 업로드, 페이지별 텍스트 추출, 원본 조회를 사용할 수 있으며, 순수 지도 그래프·좌표 생성 모듈(`backend/map_generator.py`)이 구현되어 있다.

## 팀

| 역할 | 담당 | 책임 |
| --- | --- | --- |
| PM | 유민서 | 기획·일정·이슈·품질 관리, 필요시 백엔드 구현 |
| UX·프론트엔드 | 백승빈, 손시은 | 게임·학습 경험, UI/UX 설계와 화면 구현 |
| System·백엔드 | 김수연, 최지은 | 게임 규칙, 자료 처리·AI, 저장과 시스템 통합 |

백엔드는 테스트 스켈레톤 페이지에서 기능을 검증하고, 프론트는 제출용 화면을 만들며 검증된 기능부터 연결한다. 요청·응답 예시로 병행 작업을 시작하며, 검증과 인계 기준은 [개발 참여 기준](CONTRIBUTING.md#연결-합의와-구현)을 따른다.

## 백엔드 개발용 실행

Python 3.12와 [uv](https://docs.astral.sh/uv/getting-started/installation/)를 사용한다. `.python-version`에 Python 버전, `pyproject.toml`에 직접 의존성, `uv.lock`에 설치 버전을 기록한다.

Windows에서는 루트의 `dev-backend.bat`를 더블클릭한다.

터미널에서는 저장소 루트에서 다음과 같이 실행한다.

```sh
uv run --locked python -m backend
```

브라우저 자동 열기가 실패하면 [Swagger UI](http://127.0.0.1:8000/docs)를 직접 연다. `uv`를 찾지 못하면 설치 후 터미널 또는 실행 파일을 다시 연다. 실행 파일은 실패 메시지를 읽을 수 있도록 창을 유지한다.

주소·포트 변경이나 자동 재시작이 필요한 개발 작업은 아래 명령을 사용한다.

```sh
uv sync --locked
uv run --locked uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

첫 명령은 프로젝트 전용 `.venv`와 테스트 의존성을 준비한다. 이 방식은 서버 실행 후 Swagger UI를 직접 연다. 루트 주소도 Swagger UI로 이동한다.

포트 사용 중 오류가 나오면 `--port 8001`처럼 변경하고 브라우저 주소도 맞춘다. 기존 프로세스는 해당 프로세스의 사용자가 종료한다. 개발 중 자동 재시작이 필요하면 실행 명령 끝에 `--reload`를 추가한다.

샘플 API는 API 키나 환경변수 없이 실행한다. 실행 주소와 포트는 위 명령으로 지정한다. 비밀값은 서버 환경변수 또는 Git에서 제외된 루트 `.env`에서 관리하며, 현재 명령은 `.env`를 자동으로 읽지 않는다. 프론트 코드·응답·로그에 비밀값을 넣지 않는다.

Swagger UI의 기본 JS·CSS는 외부 CDN에서 불러오므로 화면 로딩에 인터넷 연결이 필요하다. API 요청은 로컬 백엔드로 전달된다.

## 프론트엔드 탐험 지도 미리보기

Node.js 22.12 이상에서 루트의 `dev-frontend.bat`를 실행한다. 터미널에서는 `frontend` 폴더에서 최초 `npm ci`로 개발 도구를 설치한 뒤 `npm run dev`를 실행한다. TypeScript + Vite로 실행하며 <http://127.0.0.1:5173>에서 확인한다. 타입 검사·테스트·빌드는 각각 `npm run typecheck`, `npm test`, `npm run build`를 사용한다.

중앙 방사형 지도 이동·미니맵·단계별 구름 해제와 객관식 전투 흐름을 목 데이터로 확인하는 화면이다. 전투 승리 시 후속 노드가 열리고 진행도와 HP는 브라우저에 저장된다. 실제 PDF·아이템·저장 API는 아직 연결하지 않았다. 실행과 조작, API 교체 경계는 [프론트엔드 안내](frontend/README.md)를 따른다.

## API 확인

| 요청 | 결과 |
| --- | --- |
| `GET /api/health` | `200`, `{"status":"ok"}` |
| `POST /api/sample` | 문자열 검증 후 `200`, 앞뒤 공백을 제거한 메시지 반환 |
| `POST /api/materials` | `multipart/form-data`의 `file` 필드로 PDF 한 개를 보내면 `201`과 페이지별 결과 반환 |
| `GET /api/materials/{material_id}/source` | 보관한 원본 PDF 반환 (`application/pdf`). 없는 자료 ID는 `404 material_not_found` |
| `GET /openapi.json` | 요청·응답 규격 |

Swagger UI에서 `POST /api/sample` → `Try it out` → 본문 입력 → `Execute` 순서로 호출한다.

```json
{"message": "안녕하세요"}
```

위 요청은 동일한 메시지를 반환한다. 메시지는 앞뒤 공백을 제외한 1~200자 문자열이다. 빈 문자열·공백만 있는 값·필드 누락·문자열 외 타입·길이 초과·잘못된 JSON은 `422`와 FastAPI 기본 `detail` 오류 목록을 반환한다. 상태 코드와 오류의 `loc`, `type`, `msg`로 실패를 확인한다.

프론트도 같은 HTTP API를 호출한다. 프론트 개발 서버를 별도 포트로 띄울 때는 팀이 정한 개발 프록시 또는 명시적인 CORS 허용 주소를 설정한다. 현재 백엔드는 같은 출처의 Swagger UI에서 검증한다.

### PDF 자료 확인 (QS-4)

Swagger UI에서 `POST /api/materials` → `Try it out` → `file` → `Execute` 순서로 실행한다. 테스트 PDF는 컴퓨터 구조의 캐시 메모리를 주제로 직접 작성했다. [한글 본문](tests/fixtures/cache-text.pdf), [이미지 전용](tests/fixtures/cache-scan.pdf), [본문·도식·본문 3쪽](tests/fixtures/cache-mixed.pdf)을 사용할 수 있다. 이미지 전용 샘플의 응답 예시는 다음과 같다.

```json
{
  "material_id": "02c0f172-479c-4d07-8c06-18786a8a2874",
  "page_count": 1,
  "pages": [{"page_number": 1, "text": "", "text_status": "no_text"}]
}
```

쪽번호는 1부터 시작한다. `extracted`는 추출한 원문, `no_text`는 추출 가능한 글자가 없는 쪽, `extraction_failed`는 해당 쪽의 텍스트 추출 오류를 뜻한다. 뒤의 두 경우에는 빈 문자열과 원본 페이지가 남는다. 업로드 중 OCR이나 LLM 호출은 수행하지 않는다.

QS-8은 오류 응답의 `code`로 실패를 구분하고 `message`를 보여준다. 예를 들어 확장자만 PDF인 일반 텍스트 파일은 `415`와 `{"code":"unsupported_format","message":"PDF 형식의 파일을 선택해 주세요."}`를 반환한다.

| HTTP | 코드 | 재시도 안내 |
| --- | --- | --- |
| 422 | `invalid_file_count` | `file` 필드로 파일 한 개 제출 |
| 415 | `unsupported_format` | 실제 PDF 파일 선택 |
| 413 | `limit_exceeded` | 메시지에 표시된 한도(10 MiB 이하 또는 100쪽 이하)에 맞게 조정 |
| 422 | `unreadable_pdf` | 손상되었거나 페이지가 없는 PDF 교체, 암호 보호 해제 |
| 500 | `storage_failed` | 로컬 저장소 상태 확인 후 재시도 |

예를 들어 101쪽 PDF는 `413`과 `{"code":"limit_exceeded","message":"PDF는 100쪽 이하여야 합니다."}`를 반환한다. 페이지를 열 수 없는 손상 PDF는 `422`와 `{"code":"unreadable_pdf","message":"PDF 페이지를 열 수 없습니다. 원본을 확인해 주세요."}`를 반환한다.

실패 후 같은 입력에서 정상 PDF를 다시 선택해 실행한다. 성공 응답의 ID를 Swagger의 `GET /api/materials/{material_id}/source`에 입력하고 실행한 뒤, 표시된 `Request URL`을 새 탭에서 열면 브라우저 PDF 뷰어로 원본을 볼 수 있다. QS-6에서는 `backend.materials.load_material(UUID(material_id))`로 원본 경로와 페이지 결과를 함께 읽는다. 이 자료는 서버 재실행 후에도 남는다. 문제 생성·저장은 QS-6·7에서 연결한다.

## 검사와 기능 추가

```sh
uv run --locked python -m pytest
```

테스트는 샘플·상태 API, 문서 경로, PDF 업로드·추출·원본 조회, 문제 JSONL 검증, 타원형 탐험 지도 그래프·좌표 불변식을 확인한다. FastAPI 앱은 `backend/main.py`, 자료 처리와 요청·응답 모델은 `backend/materials.py`, 문제 검증은 `backend/question_validator.py`, 지도 그래프·좌표 생성은 `backend/map_generator.py`, 관련 테스트는 `backend/tests/`에 있다.

## 디렉터리

```text
frontend/           화면·사용자 입력·결과 표시
backend/            FastAPI 앱·요청/응답 모델·백엔드 테스트
scripts/            공통 실행·개발 보조 작업
tests/integration/  연결된 사용자 흐름 검증
tests/fixtures/     공유 가능한 테스트 자료
docs/               기능 명세·개발 계획
.local/             로컬 실행 데이터 (Git 제외)
```

단위 테스트는 해당 구현 가까이에 둔다. `.local/`에는 업로드 자료·생성 결과·진행 기록·로그를 보관한다. 공유 테스트 자료는 사용·공유 권한과 개인정보 포함 여부를 확인한다. 루트 `.env` 계열은 Git에서 제외하며, 비밀값 없는 `.env.example`은 공유할 수 있다.

## 개발 문서

- [CONTRIBUTING](CONTRIBUTING.md): 이슈 착수부터 검증·PR·병합까지의 협업 규칙.
- [기능 명세](docs/functional-spec.md): 서비스 규칙, 용어, 완성 목표와 초기 범위.
- [개발 계획](docs/minimum-loop-issues.md): 단계별 목표, 작업 의존 관계와 Linear 이슈.
- [AGENTS](AGENTS.md): 에이전트 작업 지침.
