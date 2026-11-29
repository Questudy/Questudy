import time

import httpx
import pytest

from backend import auth_store, question_api


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(auth_store, "AUTH_FILE", tmp_path / "auth" / "chatgpt.json")
    session = {}
    monkeypatch.setattr(question_api, "session", session)
    return session


def logged_in(expires_in=3600, refresh_token="r-1"):
    return {"access_token": "a-1", "refresh_token": refresh_token, "client_id": "c-1",
            "expires_at": time.time() + expires_in, "models": ["m-1"]}


def test_saved_login_survives_restart():
    auth_store.save(logged_in())
    loaded = auth_store.load()
    assert loaded["access_token"] == "a-1" and loaded["models"] == ["m-1"]
    auth_store.clear()
    assert auth_store.load() == {}


def test_broken_or_partial_file_is_ignored():
    auth_store.AUTH_FILE.parent.mkdir(parents=True)
    auth_store.AUTH_FILE.write_text("{not json", encoding="utf-8")
    assert auth_store.load() == {}
    auth_store.AUTH_FILE.write_text('{"access_token": "a"}', encoding="utf-8")
    assert auth_store.load() == {}


def test_valid_token_is_used_without_refresh(isolated, monkeypatch):
    isolated.update(logged_in())
    monkeypatch.setattr(httpx, "post", lambda *a, **k: pytest.fail("갱신하면 안 됩니다"))
    assert question_api.ensure_session() is True


def test_expired_token_is_refreshed_and_saved(isolated, monkeypatch):
    isolated.update(logged_in(expires_in=-10))
    sent = {}

    def fake_post(url, data, timeout):
        sent.update(data)
        return httpx.Response(200, json={"access_token": "a-2", "refresh_token": "r-2", "expires_in": 3600})

    monkeypatch.setattr(httpx, "post", fake_post)
    assert question_api.ensure_session() is True
    assert sent["grant_type"] == "refresh_token" and sent["refresh_token"] == "r-1" and sent["client_id"] == "c-1"
    assert isolated["access_token"] == "a-2" and auth_store.load()["refresh_token"] == "r-2"


def test_failed_refresh_logs_out_and_removes_file(isolated, monkeypatch):
    isolated.update(logged_in(expires_in=-10))
    auth_store.save(isolated)
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(400, json={"error": "invalid_grant"}))
    assert question_api.ensure_session() is False
    assert isolated == {} and not auth_store.AUTH_FILE.exists()


def test_logout_removes_saved_login(isolated):
    isolated.update(logged_in())
    auth_store.save(isolated)
    assert question_api.auth_logout() == {"authenticated": False}
    assert not auth_store.AUTH_FILE.exists()
