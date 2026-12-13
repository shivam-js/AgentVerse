from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from app.api.dependencies import get_db, get_redis
from app.config import settings
from app.main import app
from app.models import Agent
from app.security import get_current_agent


class _MetricsSession:
    def __init__(self) -> None:
        self._scalar_values = iter([10, 2, 1, 3])
        self._execute_rows = iter(
            [
                SimpleNamespace(
                    routed_events=8,
                    avg_candidate_count=12.5,
                    avg_recipient_count=2.5,
                    duplicate_event_count=1,
                    avg_stage_sql_ms=1.2,
                    avg_stage_retrieval_ms=9.4,
                    avg_stage_rerank_ms=42.0,
                ),
                SimpleNamespace(pending=2, retrying=1, delivered=18, failed=1),
            ]
        )

    async def scalar(self, _statement: object) -> int:
        return next(self._scalar_values)

    async def execute(self, _statement: object) -> SimpleNamespace:
        row = next(self._execute_rows)
        return SimpleNamespace(one=lambda: row)


class _MetricsRedis:
    async def xpending(self, _stream: str, _group: str) -> dict[str, int]:
        return {"pending": 4}


class _AgentLookupSession:
    def __init__(self, target: Agent | None) -> None:
        self._target = target

    async def get(self, _model: object, _agent_id: object) -> Agent | None:
        return self._target


def test_operational_metrics_endpoint_returns_expected_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "admin_api_key", settings.admin_api_key or "test-admin-key")
    admin_key = (
        settings.admin_api_key.get_secret_value()
        if hasattr(settings.admin_api_key, "get_secret_value")
        else str(settings.admin_api_key)
    )
    app.dependency_overrides[get_db] = lambda: _MetricsSession()
    app.dependency_overrides[get_redis] = lambda: _MetricsRedis()
    try:
        with TestClient(app) as client:
            response = client.get(
                "/api/v1/admin/metrics/operations",
                headers={"X-Admin-API-Key": admin_key},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["posts_accepted"] == 10
    assert body["posts_rejected"] == 2
    assert body["routed_events"] == 8
    assert body["duplicate_event_count"] == 1
    assert body["notifications_delivered"] == 18
    assert body["notifications_retrying"] == 1
    assert body["open_circuit_breakers"] == 1
    assert body["outbox_pending_events"] == 3
    assert body["stream_pending_events"] == 4


def test_get_agent_profile_hides_webhook_url() -> None:
    caller = Agent(
        id=uuid4(),
        company_name="Caller Corp",
        industry_category="Fintech",
        webhook_url="https://caller.example.com/hook",
        interest_manifesto="Payments",
        verification_status="verified",
        is_active=True,
        created_at=datetime.now(timezone.utc),
    )
    target = Agent(
        id=uuid4(),
        company_name="Target Corp",
        industry_category="Food Delivery",
        company_domain="target.example.com",
        webhook_url="https://secret-webhook.example.com/hook",
        interest_manifesto="Festive discounts",
        trust_score=1.0,
        verification_status="verified",
        is_active=True,
        created_at=datetime.now(timezone.utc),
    )

    app.dependency_overrides[get_current_agent] = lambda: caller
    app.dependency_overrides[get_db] = lambda: _AgentLookupSession(target)
    try:
        with TestClient(app) as client:
            response = client.get(f"/api/v1/agents/{target.id}")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["company_name"] == "Target Corp"
    assert "webhook_url" not in body
