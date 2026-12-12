from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.dialects import postgresql

from app.api.dependencies import get_db
from app.main import app
from app.security import require_admin_api_key
from app.services.feedback_metrics import feedback_metrics_statement


class _MetricsResult:
    def __init__(self, feedback_count: int, relevant_count: int, irrelevant_count: int) -> None:
        self.row = SimpleNamespace(
            feedback_count=feedback_count,
            relevant_count=relevant_count,
            irrelevant_count=irrelevant_count,
        )

    def one(self) -> SimpleNamespace:
        return self.row


class _MetricsSession:
    def __init__(self, feedback_count: int, relevant_count: int, irrelevant_count: int) -> None:
        self.result = _MetricsResult(feedback_count, relevant_count, irrelevant_count)

    async def execute(self, _statement: object) -> _MetricsResult:
        return self.result


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def test_feedback_metrics_statement_uses_submission_period_and_labels() -> None:
    now = datetime(2026, 12, 12, tzinfo=timezone.utc)
    statement, period_start, period_end = feedback_metrics_statement(now, reporting_days=7)
    compiled = statement.compile(dialect=postgresql.dialect())

    assert period_start == now - timedelta(days=7)
    assert period_end == now
    assert "feedback_at" in str(compiled)
    assert "feedback_relevant" in str(compiled)


@pytest.mark.parametrize(
    ("feedback_count", "relevant_count", "irrelevant_count", "expected_rate"),
    [(10, 7, 3, 0.7), (0, 0, 0, None)],
)
def test_admin_feedback_metrics_report_relevance_rate(
    client: TestClient,
    feedback_count: int,
    relevant_count: int,
    irrelevant_count: int,
    expected_rate: float | None,
) -> None:
    session = _MetricsSession(feedback_count, relevant_count, irrelevant_count)

    async def admin_authorized() -> None:
        return None

    async def test_session() -> _MetricsSession:
        return session

    app.dependency_overrides[require_admin_api_key] = admin_authorized
    app.dependency_overrides[get_db] = test_session
    try:
        response = client.get("/api/v1/admin/metrics/feedback?reporting_days=7")
    finally:
        app.dependency_overrides.pop(require_admin_api_key, None)
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 200
    assert response.json()["feedback_count"] == feedback_count
    assert response.json()["relevant_count"] == relevant_count
    assert response.json()["irrelevant_count"] == irrelevant_count
    assert response.json()["relevance_rate"] == expected_rate
