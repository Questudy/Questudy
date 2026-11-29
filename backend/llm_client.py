import httpx
import json

from backend.oauth_client import login, exchange_code

BASE_URL = "https://api.openai.com/v1"


# 사용 가능한 모델 목록 조회
def get_models(access_token):
    response = httpx.get(
        f"{BASE_URL}/models",
        headers={
            "Authorization": f"Bearer {access_token}"
        },
        timeout=30
    )

    if response.status_code != 200:
        raise RuntimeError(
            f"모델 조회 실패: HTTP {response.status_code}"
        )

    body = response.json()

    if "models" not in body:
        raise RuntimeError("모델 목록이 응답에 없습니다.")

    return [
        model["slug"]
        for model in body["models"]
        if model.get("visibility") == "list"
    ]

# 실패 이벤트에서 오류 코드·메시지만 꺼낸다 (생성된 본문은 꺼내지 않는다)
def _event_error(event):
    response = event.get("response") or {}
    error = event.get("error") or response.get("error") or {}
    if not isinstance(error, dict):
        error = {"message": str(error)}
    parts = [
        error.get("code") or event.get("code"),
        error.get("message") or event.get("message"),
        (response.get("incomplete_details") or {}).get("reason"),
    ]
    text = " / ".join(str(p) for p in parts if p)
    return (text or f"(이벤트 필드: {sorted(event)})")[:300]


def call_llm(prompt, access_token, model):
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json"
    }

    payload = {
        "model": model,
        "input": [
            {"role": "user", "content": prompt}
        ],
        "store": False,
        "stream": True
    }

    texts = []
    completed = False

    with httpx.stream(
        "POST",
        f"{BASE_URL}/responses",
        headers=headers,
        json=payload,
        timeout=240
    ) as response:

        if response.status_code != 200:
            # 응답 본문의 오류 코드·메시지를 함께 남긴다 (요청한 자료 내용은 포함하지 않는다)
            body = response.read().decode("utf-8", "replace")[:300]
            raise RuntimeError(
                f"LLM 호출 실패: HTTP {response.status_code} {body}"
            )

        for line in response.iter_lines():

            if not line.startswith("data:"):
                continue

            data = line[5:].strip()

            if not data or data == "[DONE]":
                continue

            event = json.loads(data)
            event_type = event.get("type")

            if event_type == "response.output_text.delta":
                texts.append(event["delta"])

            elif event_type == "response.completed":
                completed = True
                break

            elif event_type in (
                "response.failed",
                "response.incomplete",
                "response.cancelled",
                "error"
            ):
                raise RuntimeError(
                    f"LLM 생성 실패: {event_type} {_event_error(event)}"
                )

    if not completed:
        raise RuntimeError("LLM 응답이 정상적으로 완료되지 않았습니다.")

    result = "".join(texts).strip()

    if not result:
        raise RuntimeError("LLM 응답이 비어 있습니다.")

    return result

if __name__ == "__main__":
    auth = login()
    tokens = exchange_code(auth)

    access_token = tokens["access_token"]
    models = get_models(access_token)

    if not models:
        raise RuntimeError("사용 가능한 모델이 없습니다.")

    model = models[0]

    print("사용 모델:", model)
    print("LLM 호출 중...")

    result = call_llm(
        prompt="설명 없이 Hello Questudy만 출력하세요.",
        access_token=access_token,
        model=model
    )

    print("LLM 응답:", result)