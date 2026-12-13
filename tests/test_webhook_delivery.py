import hashlib
import hmac
import json
import socket
from datetime import datetime, timedelta, timezone
from time import time
from typing import Any, cast
from uuid import uuid4

import aiohttp
import pytest
from aiohttp.abc import AbstractResolver
from fastapi.testclient import TestClient

from app.config import settings
from app.dev.webhook_receiver import app as receiver_app, received_deliveries
from app.models import Post, WebhookDelivery
from app.services.webhook_sender import (
    PublicAddressResolver,
    UnsafeWebhookDestination,
    send_webhook,
    signature_headers,
)
from app.workers.webhook_delivery import _delivery_payload, _record_result


class _Resolver(AbstractResolver):
    def __init__(self, address: str) -> None:
        self.address = address

    async def resolve(
        self,
        host: str,
        port: int = 0,
        family: int = socket.AF_INET,
    ) -> list[dict[str, Any]]:
        return [
            {
                "hostname": host,
                "host": self.address,
                "port": port,
                "family": family,
                "proto": 0,
                "flags": 0,
            }
        ]

    async def close(self) -> None:
        return None


class _Response:
    status = 202

    def __init__(self) -> None:
        self.closed = False

    async def __aenter__(self) -> "_Response":
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    def close(self) -> None:
        self.closed = True


class _Client:
    def __init__(self) -> None:
        self.request: tuple[str, dict[str, Any]] | None = None
        self.response = _Response()

    def post(self, url: str, **kwargs: Any) -> _Response:
        self.request = (url, kwargs)
        return self.response


def _delivery(attempts: int = 1) -> WebhookDelivery:
    return WebhookDelivery(
        id=uuid4(),
        post_id=uuid4(),
        target_agent_id=uuid4(),
        attempts=attempts,
    )


def test_webhook_payload_includes_the_post_category() -> None:
    post = Post(
        id=uuid4(),
        author_agent_id=uuid4(),
        title="Partner offer",
        category="food delivery",
        content="Offer details",
        created_at=datetime.now(timezone.utc),
    )

    payload = _delivery_payload(_delivery(), post)

    assert payload["data"]["category"] == "food delivery"


@pytest.mark.asyncio
async def test_public_resolver_rejects_private_dns_answers() -> None:
    resolver = PublicAddressResolver(_Resolver("127.0.0.1"))

    with pytest.raises(UnsafeWebhookDestination):
        await resolver.resolve("hooks.example.com", 443)

    await resolver.close()


def test_signature_uses_timestamp_and_exact_request_body() -> None:
    body = b'{"event":"post.published"}'
    timestamp = "1700000000"
    secret = "local-test-secret-that-is-at-least-32-bytes"
    expected = hmac.new(
        secret.encode("utf-8"),
        timestamp.encode("ascii") + b"." + body,
        hashlib.sha256,
    ).hexdigest()

    headers = signature_headers("delivery-123", body, secret, timestamp)

    assert headers["X-AgentVerse-Signature"] == f"sha256={expected}"
    assert headers["Idempotency-Key"] == "delivery-123"
    assert headers["X-AgentVerse-Timestamp"] == timestamp


@pytest.mark.asyncio
async def test_sender_disables_redirects_and_sets_signed_headers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "webhook_secret", "local-test-secret-that-is-at-least-32-bytes")
    client = _Client()

    response_status = await send_webhook(
        cast(aiohttp.ClientSession, client),
        "https://hooks.example.com/events",
        "delivery-123",
        {"event": "post.published"},
    )

    assert response_status == 202
    assert client.request is not None
    assert client.response.closed is True
    url, options = client.request
    assert url == "https://hooks.example.com/events"
    assert options["allow_redirects"] is False
    assert options["headers"]["Idempotency-Key"] == "delivery-123"
    assert options["headers"]["X-AgentVerse-Signature"].startswith("sha256=")


def test_signature_rejects_placeholder_or_weak_secrets() -> None:
    with pytest.raises(RuntimeError, match="WEBHOOK_SECRET"):
        signature_headers("delivery-123", b"{}", "replace-with-a-long-random-secret")

    with pytest.raises(RuntimeError, match="WEBHOOK_SECRET"):
        signature_headers("delivery-123", b"{}", "too-short")


def test_local_receiver_verifies_signatures_and_deduplicates_deliveries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "webhook_test_receiver_enabled", True)
    monkeypatch.setattr(settings, "webhook_secret", "local-test-secret-that-is-at-least-32-bytes")
    received_deliveries.clear()
    delivery_id = "delivery-123"
    payload = {"event": "post.published", "delivery_id": delivery_id}
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    timestamp = str(int(time()))
    headers = {
        **signature_headers(
            delivery_id,
            body,
            settings.webhook_secret,
            timestamp,
        ),
        "X-AgentVerse-Event": "post.published",
    }

    try:
        with TestClient(receiver_app) as client:
            first = client.post("/webhooks", content=body, headers=headers)
            duplicate = client.post("/webhooks", content=body, headers=headers)
            conflicting_body = json.dumps(
                {"event": "post.published", "delivery_id": delivery_id, "changed": True},
                separators=(",", ":"),
                sort_keys=True,
            ).encode("utf-8")
            conflicting_headers = {
                **signature_headers(
                    delivery_id,
                    conflicting_body,
                    settings.webhook_secret,
                    timestamp,
                ),
                "X-AgentVerse-Event": "post.published",
            }
            conflict = client.post(
                "/webhooks",
                content=conflicting_body,
                headers=conflicting_headers,
            )
            listing = client.get("/deliveries")

        assert first.status_code == 200
        assert first.json()["duplicate"] is False
        assert duplicate.json()["duplicate"] is True
        assert conflict.status_code == 409
        assert listing.json()["count"] == 1
    finally:
        received_deliveries.clear()


@pytest.mark.parametrize(
    ("http_status", "attempts", "expected_status", "expected_delay"),
    [
        (204, 1, "DELIVERED", None),
        (503, 1, "RETRYING", 1),
        (400, 1, "FAILED", None),
        (None, settings.webhook_delivery_max_attempts, "FAILED", None),
    ],
)
def test_delivery_outcomes_set_status_and_retry_schedule(
    http_status: int | None,
    attempts: int,
    expected_status: str,
    expected_delay: int | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.workers.webhook_delivery.random.uniform",
        lambda _minimum, maximum: maximum,
    )
    now = datetime.now(timezone.utc)
    delivery = _delivery(attempts)

    _record_result(delivery, now, http_status, "test failure")

    assert delivery.status == expected_status
    if expected_delay is None:
        assert delivery.next_attempt_at is None
    else:
        assert delivery.next_attempt_at == now + timedelta(seconds=expected_delay)
    if expected_status == "DELIVERED":
        assert delivery.delivered_at == now


@pytest.mark.parametrize(
    ("attempts", "expected_window"),
    [(1, (0.5, 1.0)), (10, (150.0, 300.0))],
)
def test_retry_delay_uses_bounded_jitter(
    attempts: int,
    expected_window: tuple[float, float],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "webhook_delivery_max_attempts", attempts + 1)
    now = datetime.now(timezone.utc)
    delivery = _delivery(attempts)
    observed_window: list[tuple[float, float]] = []

    def choose_midpoint(minimum: float, maximum: float) -> float:
        observed_window.append((minimum, maximum))
        return (minimum + maximum) / 2

    monkeypatch.setattr(
        "app.workers.webhook_delivery.random.uniform",
        choose_midpoint,
    )
    _record_result(delivery, now, 503, "test failure")

    assert observed_window == [expected_window]
    assert delivery.next_attempt_at == now + timedelta(
        seconds=sum(expected_window) / 2
    )
