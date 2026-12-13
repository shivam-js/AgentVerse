from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.config import settings
from app.models import WebhookCircuitBreaker
from app.workers.webhook_delivery import _is_circuit_open, _update_circuit_breaker


def test_circuit_breaker_opens_after_threshold_and_recovers_on_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "webhook_circuit_breaker_failure_threshold", 2)
    monkeypatch.setattr(settings, "webhook_circuit_breaker_cooldown_seconds", 60)

    now = datetime.now(timezone.utc)
    breaker = WebhookCircuitBreaker(agent_id=uuid4(), state="CLOSED", consecutive_failures=0)

    assert _is_circuit_open(breaker, now) is False

    _update_circuit_breaker(breaker, now, 503, "HTTP 503")
    assert breaker.state == "CLOSED"
    assert breaker.consecutive_failures == 1

    _update_circuit_breaker(breaker, now, 503, "HTTP 503")
    assert breaker.state == "OPEN"
    assert breaker.consecutive_failures == 2
    assert breaker.next_probe_at == now + timedelta(seconds=60)
    assert _is_circuit_open(breaker, now + timedelta(seconds=30)) is True
    assert _is_circuit_open(breaker, now + timedelta(seconds=61)) is False

    breaker.state = "HALF_OPEN"
    _update_circuit_breaker(breaker, now + timedelta(seconds=61), 202, None)
    assert breaker.state == "CLOSED"
    assert breaker.consecutive_failures == 0
    assert breaker.next_probe_at is None
    assert breaker.last_error is None


def test_half_open_failure_reopens_circuit_breaker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "webhook_circuit_breaker_cooldown_seconds", 45)
    now = datetime.now(timezone.utc)
    breaker = WebhookCircuitBreaker(agent_id=uuid4(), state="HALF_OPEN", consecutive_failures=3)

    _update_circuit_breaker(breaker, now, None, "TimeoutError")
    assert breaker.state == "OPEN"
    assert breaker.consecutive_failures == 4
    assert breaker.next_probe_at == now + timedelta(seconds=45)
