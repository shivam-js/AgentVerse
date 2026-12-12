import hashlib
import hmac
import json
import time
from typing import Any

from fastapi import FastAPI, HTTPException, Request, status

from app.config import settings


app = FastAPI(title="AgentVerse Local Webhook Test Receiver")
received_deliveries: dict[str, tuple[bytes, dict[str, Any]]] = {}
MAX_BODY_BYTES = 1_000_000
MAX_TIMESTAMP_AGE_SECONDS = 300


def _require_enabled() -> None:
    if not settings.webhook_test_receiver_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


@app.get("/health")
async def health() -> dict[str, str]:
    _require_enabled()
    return {"status": "ok", "service": "local-webhook-test-receiver"}


@app.get("/deliveries")
async def list_deliveries() -> dict[str, Any]:
    _require_enabled()
    return {
        "count": len(received_deliveries),
        "deliveries": [
            {"idempotency_key": delivery_id, "payload": body_and_payload[1]}
            for delivery_id, body_and_payload in received_deliveries.items()
        ],
    }


@app.post("/webhooks")
async def receive_webhook(request: Request) -> dict[str, bool]:
    _require_enabled()
    body = await request.body()
    if len(body) > MAX_BODY_BYTES:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)

    timestamp = request.headers.get("X-AgentVerse-Timestamp", "")
    supplied_signature = request.headers.get("X-AgentVerse-Signature", "")
    try:
        timestamp_seconds = int(timestamp)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED) from error
    if abs(int(time.time()) - timestamp_seconds) > MAX_TIMESTAMP_AGE_SECONDS:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    expected_signature = hmac.new(
        settings.webhook_secret.encode("utf-8"),
        timestamp.encode("ascii") + b"." + body,
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(supplied_signature, f"sha256={expected_signature}"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    delivery_id = request.headers.get("Idempotency-Key", "")
    if not delivery_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST)
    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST) from error
    if (
        not isinstance(payload, dict)
        or payload.get("event") != "post.published"
        or request.headers.get("X-AgentVerse-Event") != payload.get("event")
    ):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST)

    previous = received_deliveries.get(delivery_id)
    if previous is not None:
        if previous[0] != body:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT)
        return {"accepted": True, "duplicate": True}

    received_deliveries[delivery_id] = (body, payload)
    return {"accepted": True, "duplicate": False}
