"""ChatGPT 로그인 정보를 이 컴퓨터에 남겨 백엔드를 다시 켜도 로그인을 유지한다.

저장 위치: `.local/auth/chatgpt.json` (Git 제외). 토큰을 평문으로 두므로 이 파일을 공유·커밋하지 않는다.
로그아웃하면 파일을 지운다. 액세스 토큰이 만료되면 리프레시 토큰으로 새로 받고, 실패하면 다시 로그인하게 한다.
"""

import json
import time
from pathlib import Path

import httpx

from backend.oauth_client import RESOURCE, TOKEN_URL

AUTH_FILE = Path(__file__).resolve().parents[1] / ".local" / "auth" / "chatgpt.json"
EXPIRY_MARGIN = 60
"""만료 직전 토큰으로 긴 LLM 호출을 시작하지 않도록 둔 여유(초)."""

FIELDS = ("access_token", "refresh_token", "client_id", "expires_at", "models", "model")
"""model: 설정 화면에서 고른 모델. 없으면 목록의 첫 모델을 쓴다."""


def load():
    """저장된 로그인 정보. 없거나 읽을 수 없으면 빈 dict."""
    try:
        data = json.loads(AUTH_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or not data.get("access_token") or not data.get("models"):
        return {}
    return {k: data[k] for k in FIELDS if k in data}


def save(session):
    AUTH_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = AUTH_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({k: session[k] for k in FIELDS if k in session}), encoding="utf-8")
    tmp.replace(AUTH_FILE)


def clear():
    AUTH_FILE.unlink(missing_ok=True)


def expired(session):
    return time.time() >= session.get("expires_at", 0) - EXPIRY_MARGIN


def refresh(session):
    """리프레시 토큰으로 새 액세스 토큰을 받아 session을 갱신한다. 성공하면 True."""
    if not session.get("refresh_token") or not session.get("client_id"):
        return False
    try:
        response = httpx.post(
            TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "client_id": session["client_id"],
                "refresh_token": session["refresh_token"],
                "resource": RESOURCE,
            },
            timeout=30,
        )
        tokens = response.json() if response.status_code == 200 else {}
        expires_in = int(tokens.get("expires_in", 0))
    except (httpx.HTTPError, ValueError):
        return False
    if not tokens.get("access_token") or expires_in <= 0:
        return False
    session.update({
        "access_token": tokens["access_token"],
        "refresh_token": tokens.get("refresh_token") or session["refresh_token"],
        "expires_at": time.time() + expires_in,
    })
    save(session)
    return True
