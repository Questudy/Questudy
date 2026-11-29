import time
from threading import Lock
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend import auth_store
from backend.oauth_client import login, exchange_code
from backend.llm_client import get_models, call_llm
from backend.question_generator import generate_questions_from_material


router = APIRouter(prefix="/api")

# 로컬 사용자 인증 세션. 저장해 둔 로그인 정보가 있으면 서버를 켤 때 불러온다.
session = auth_store.load()
session_lock = Lock()


# 토큰이 만료됐으면 리프레시 토큰으로 갱신한다. 쓸 수 있는 토큰이 있으면 True. session_lock 안에서 부른다.
def ensure_session():
    if not session.get("access_token"):
        return False

    if not auth_store.expired(session):
        return True

    if auth_store.refresh(session):
        return True

    session.clear()
    auth_store.clear()
    return False


# 문제 생성에 쓸 모델: 설정에서 고른 모델, 없거나 목록에 없으면 목록의 첫 모델. session_lock 안에서 부른다.
def preferred_model():
    models = session.get("models") or []
    chosen = session.get("model")
    return chosen if chosen in models else (models[0] if models else None)


class ModelChoice(BaseModel):
    model: str


# 문제 생성 요청 데이터
class QuestionGenerateRequest(BaseModel):
    material_id: UUID
    difficulty: Literal["하", "중", "상"]
    questions_per_node: int = Field(default=1, ge=1)
    model: str | None = None


# 로그인 여부 및 토큰 만료 확인
def require_session():
    if not session.get("access_token"):
        raise HTTPException(
            status_code=401,
            detail="ChatGPT 로그인이 필요합니다."
        )

    if not ensure_session():
        raise HTTPException(
            status_code=401,
            detail="인증이 만료되었습니다. 다시 로그인하세요."
        )

    return session


# ChatGPT 로그인
@router.post("/auth/login", tags=["인증"])
def auth_login():
    if not session_lock.acquire(blocking=False):
        raise HTTPException(
            status_code=409,
            detail="다른 인증 또는 생성 작업이 진행 중입니다."
        )

    try:
        session.clear()

        auth = login()
        tokens = exchange_code(auth)

        access_token = tokens["access_token"]
        models = get_models(access_token)

        if not models:
            raise RuntimeError("사용 가능한 모델이 없습니다.")

        expires_in = int(tokens["expires_in"])

        if expires_in <= 0:
            raise RuntimeError("유효하지 않은 토큰 만료 시간입니다.")

        session.update({
            "access_token": access_token,
            "refresh_token": tokens.get("refresh_token"),
            "client_id": auth["client_id"],
            "expires_at": time.time() + expires_in,
            "models": models
        })
        auth_store.save(session)

        return {
            "authenticated": True,
            "models": models,
            "default_model": models[0]
        }

    except Exception:
        session.clear()
        auth_store.clear()

        raise HTTPException(
            status_code=502,
            detail="ChatGPT 인증 또는 모델 조회에 실패했습니다."
        )

    finally:
        session_lock.release()


# 로그인 상태 확인
@router.get("/auth/status", tags=["인증"])
def auth_status():
    with session_lock:
        authenticated = ensure_session()
        if not authenticated:
            return {"authenticated": False}
        return {"authenticated": True, "models": session["models"], "model": preferred_model()}


# 사용 가능한 모델 목록 조회
@router.get("/models", tags=["인증"])
def models():
    with session_lock:
        current = require_session()

        return {
            "models": current["models"],
            "default_model": current["models"][0]
        }


# 문제 생성에 쓸 모델 고르기 (설정 화면). 로그인 정보와 함께 저장한다.
@router.put("/auth/model", tags=["인증"])
def choose_model(body: ModelChoice):
    with session_lock:
        current = require_session()
        if body.model not in current["models"]:
            raise HTTPException(status_code=400, detail="사용할 수 없는 모델입니다.")
        current["model"] = body.model
        auth_store.save(current)
        return {"model": body.model}


# 로그아웃
@router.post("/auth/logout", tags=["인증"])
def auth_logout():
    with session_lock:
        session.clear()
        auth_store.clear()

    return {"authenticated": False}


# PDF 기반 문제 생성
@router.post("/questions/generate", tags=["문제 생성"])
def generate(body: QuestionGenerateRequest):

    with session_lock:
        current = require_session()

        access_token = current["access_token"]
        available_models = current["models"]

        model = body.model or preferred_model()

        if model not in available_models:
            raise HTTPException(
                status_code=400,
                detail="사용할 수 없는 모델입니다."
            )

        # 동일한 인증 토큰으로 LLM 호출
        def request_llm(prompt):
            start = time.perf_counter()

            print(f"LLM 호출 시작 / 입력 길이: {len(prompt):,}자")

            result = call_llm(prompt, access_token, model)

            elapsed = time.perf_counter() - start

            print(f"LLM 호출 완료 / 소요 시간: {elapsed:.2f}초")
            print(f"응답 길이: {len(result):,}자")

            return result

        try:
            return generate_questions_from_material(
                material_id=body.material_id,
                difficulty=body.difficulty,
                questions_per_node=body.questions_per_node,
                call_llm=request_llm
            )

        except ValueError as e:
            raise HTTPException(
                status_code=422,
                detail=str(e)
            ) from e

        except RuntimeError:
            raise HTTPException(
                status_code=502,
                detail="LLM 문제 생성에 실패했습니다."
            )