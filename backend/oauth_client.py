import base64
import hashlib
import secrets
import uuid
from urllib.parse import urlencode

import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs

import httpx

AUTHORIZE_URL = "https://auth.openai.com/api/accounts/authorize"
TOKEN_URL = "https://auth.openai.com/api/accounts/oauth/token"

RESOURCE = "https://api.openai.com/v1"
REDIRECT_URI = "http://127.0.0.1:1455/auth/callback"

SCOPES = (
    "openid profile email offline_access "
    "resource.invoke chatgpt.tokens.use.direct"
)


# PKCE 인증에 필요한 verifier와 challenge 생성
def generate_pkce():
    verifier = secrets.token_urlsafe(64)

    digest = hashlib.sha256(
        verifier.encode("ascii")
    ).digest()

    challenge = base64.urlsafe_b64encode(
        digest
    ).decode("ascii").rstrip("=")

    return verifier, challenge


# ChatGPT OAuth 로그인 URL 생성
def build_authorization_url(host_id):
    verifier, challenge = generate_pkce()

    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)

    params = {
        "client_id": "dynamic_agent_client",
        "agent_name_hint": "Questudy",
        "ext_agent_host_id": host_id,
        "response_type": "code",
        "redirect_uri": REDIRECT_URI,
        "scope": SCOPES,
        "resource": RESOURCE,
        "state": state,
        "nonce": nonce,
        "code_challenge_method": "S256",
        "code_challenge": challenge
    }

    return {
        "url": AUTHORIZE_URL + "?" + urlencode(params),
        "verifier": verifier,
        "state": state,
        "nonce": nonce
    }

# 브라우저 로그인 후 인증 코드 수신
def login():
    host_id = f"urn:uuid:{uuid.uuid4()}"
    auth = build_authorization_url(host_id)

    result = {}

    class CallbackHandler(BaseHTTPRequestHandler):

        def do_GET(self):
            parsed = urlparse(self.path)

            if parsed.path != "/auth/callback":
                self.send_error(404)
                return

            params = parse_qs(parsed.query)

            if params.get("state", [None])[0] != auth["state"]:
                self.send_error(400, "Invalid state")
                return

            if "error" in params:
                result["error"] = params["error"][0]
                self.send_error(400, "Login failed")
                return

            code = params.get("code", [None])[0]

            if not code:
                self.send_error(400, "Missing code")
                return

            client_id = params.get("client_id", [None])[0]

            if not client_id or client_id == "dynamic_agent_client":
                result["error"] = "발급된 Client ID가 없습니다."
                self.send_error(400, "Missing issued client ID")
                return

            result["code"] = code
            result["client_id"] = client_id

            self.send_response(200)
            self.end_headers()
            self.wfile.write(
                b"Login callback received. Close this window."
            )

        def log_message(self, format, *args):
            pass

    with HTTPServer(
        ("127.0.0.1", 1455), CallbackHandler
    ) as server:

        server.timeout = 180

        print("브라우저에서 ChatGPT에 로그인하세요.")
        webbrowser.open(auth["url"])

        server.handle_request()

    if "error" in result:
        raise RuntimeError(result["error"])

    if "code" not in result:
        raise RuntimeError("인증 코드를 받지 못했습니다.")

    print("OAuth 인증 코드 수신 성공")

    return {
    "code": result["code"],
    "client_id": result["client_id"],
    "verifier": auth["verifier"],
    "nonce": auth["nonce"],
    "host_id": host_id
}

# 인증 코드를 토큰으로 교환
def exchange_code(auth):
    response = httpx.post(
        TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "client_id": auth["client_id"],
            "code": auth["code"],
            "redirect_uri": REDIRECT_URI,
            "code_verifier": auth["verifier"],
            "resource": RESOURCE
        },
        timeout=30
    )

    if response.status_code != 200:
        try:
            error = response.json().get("error", "unknown")
        except ValueError:
            error = "unknown"

        raise RuntimeError(
            f"토큰 발급 실패: HTTP {response.status_code}, {error}"
        )

    tokens = response.json()

    if not tokens.get("access_token"):
        raise RuntimeError("Access Token이 없습니다.")

    print("Access Token 발급 성공")

    return tokens

if __name__ == "__main__":
    auth = login()
    tokens = exchange_code(auth)

    print("Refresh Token 존재:", bool(tokens.get("refresh_token")))
    print("ID Token 존재:", bool(tokens.get("id_token")))
    print("토큰 만료 시간:", tokens.get("expires_in"))