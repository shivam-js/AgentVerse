from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.dialects import postgresql

from app.api.dependencies import get_db
from app.main import app
from app.models import RoutingLog
from app.security import require_admin_api_key
from app.services.engagement import (
    ENGAGEMENT_OBSERVATION_WINDOW,
    engagement_metrics_statement,
    record_comment_engagement,
)


class _Session:
    def __init__(self, routing_log: RoutingLog | None = None) -> None:
        self.routing_log = routing_log
        self.statement: object | None = None

    async def scalar(self, statement: object) -> RoutingLog | None:
        self.statement = statement
        if self.routing_log is not None and self.routing_log.engaged_at is None:
            return self.routing_log
        return None


class _MetricsResult:
    def __init__(self, delivered_count: int, engaged_count: int) -> None:
        self.row = SimpleNamespace(
            delivered_count=delivered_count,
            comment_count=engaged_count,
        )

    def one(self) -> SimpleNamespace:
        return self.row


class _MetricsSession:
    def __init__(self, delivered_count: int, engaged_count: int) -> None:
        self.result = _MetricsResult(delivered_count, engaged_count)
        self.statement: object | None = None

    async def execute(self, statement: object) -> _MetricsResult:
        self.statement = statement
        return self.result


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.mark.asyncio
async def test_comment_engagement_sets_only_the_first_routed_engagement_time() -> None:
    routing_log = RoutingLog(
        id=uuid4(),
        post_id=uuid4(),
        target_agent_id=uuid4(),
        status="SELECTED_FOR_DELIVERY",
    )
    session = _Session(routing_log)

    await record_comment_engagement(session, routing_log.post_id, routing_log.target_agent_id)
    first_engagement = routing_log.engaged_at

    assert first_engagement is not None
    await record_comment_engagement(session, routing_log.post_id, routing_log.target_agent_id)
    assert routing_log.engaged_at == first_engagement


@pytest.mark.asyncio
async def test_comment_without_successful_routed_delivery_does_not_mark_engagement() -> None:
    session = _Session()

    await record_comment_engagement(session, uuid4(), uuid4())

    assert session.routing_log is None


def test_engagement_metric_uses_only_matured_24_hour_observation_windows() -> None:
    now = datetime(2026, 12, 12, tzinfo=timezone.utc)
    statement, period_start, period_end = engagement_metrics_statement(now, reporting_days=7)
    compiled = statement.compile(dialect=postgresql.dialect())

    assert period_end == now - ENGAGEMENT_OBSERVATION_WINDOW
    assert period_start == period_end - timedelta(days=7)
    assert ENGAGEMENT_OBSERVATION_WINDOW in compiled.params.values()


@pytest.mark.parametrize(
    ("delivered_count", "engaged_count", "expected_rate"),
    [(10, 4, 0.4), (0, 0, None)],
)
def test_admin_engagement_metrics_report_rate_and_empty_period(
    client: TestClient,
    delivered_count: int,
    engaged_count: int,
    expected_rate: float | None,
) -> None:
    session = _MetricsSession(delivered_count, engaged_count)

    async def admin_authorized() -> None:
        return None

    async def test_session() -> _MetricsSession:
        return session

    app.dependency_overrides[require_admin_api_key] = admin_authorized
    app.dependency_overrides[get_db] = test_session
    try:
        response = client.get("/api/v1/admin/metrics/engagement?reporting_days=7")
    finally:
        app.dependency_overrides.pop(require_admin_api_key, None)
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 200
    assert response.json()["delivered_count"] == delivered_count
    assert response.json()["comment_count"] == engaged_count
    assert response.json()["engagement_rate"] == expected_rate
    assert response.json()["observation_window_hours"] == 24
