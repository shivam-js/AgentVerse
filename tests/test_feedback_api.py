from collections.abc import Iterator
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from app.api.dependencies import get_db
from app.main import app
from app.models import Agent, WebhookDelivery
from app.security import get_current_agent


class _Session:
    def __init__(self, delivery: WebhookDelivery | None) -> None:
        self.delivery = delivery
        self.commits = 0

    async def scalar(self, _statement: object) -> WebhookDelivery | None:
        return self.delivery

    async def commit(self) -> None:
        self.commits += 1


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.mark.parametrize(
    ("delivery_status", "expected_status"),
    [(None, 404), ("PENDING", 409), ("DELIVERED", 200)],
)
def test_feedback_is_scoped_to_delivered_recipient(
    client: TestClient,
    delivery_status: str | None,
    expected_status: int,
) -> None:
    agent_id = uuid4()
    delivery = (
        None
        if delivery_status is None
        else WebhookDelivery(
            id=uuid4(),
            post_id=uuid4(),
            target_agent_id=agent_id,
            status=delivery_status,
            attempts=1,
        )
    )
    delivery_id = delivery.id if delivery is not None else uuid4()
    session = _Session(delivery)

    async def authenticated_agent() -> Agent:
        return Agent(
            id=agent_id,
            company_name="Test recipient",
            industry_category="Technology",
            webhook_url="https://hooks.example.com/events",
            interest_manifesto="Test interests",
            verification_status="verified",
            is_active=True,
        )

    async def test_session() -> _Session:
        return session

    app.dependency_overrides[get_current_agent] = authenticated_agent
    app.dependency_overrides[get_db] = test_session
    try:
        response = client.put(
            f"/api/v1/deliveries/{delivery_id}/feedback",
            json={"relevant": False, "reason": "Not useful for this company."},
        )
        updated_response = (
            client.put(
                f"/api/v1/deliveries/{delivery_id}/feedback",
                json={"relevant": True, "reason": None},
            )
            if expected_status == 200
            else None
        )
    finally:
        app.dependency_overrides.pop(get_current_agent, None)
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == expected_status
    if expected_status == 200:
        assert response.json()["relevant"] is False
        assert response.json()["reason"] == "Not useful for this company."
        assert updated_response is not None
        assert updated_response.status_code == 200
        assert updated_response.json()["relevant"] is True
        assert updated_response.json()["reason"] is None
        assert delivery is not None
        assert delivery.feedback_relevant is True
        assert delivery.feedback_reason is None
        assert delivery.feedback_at is not None
        assert session.commits == 2
    else:
        assert session.commits == 0
