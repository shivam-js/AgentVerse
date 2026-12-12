from collections.abc import Iterator
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from app.api.dependencies import get_db
from app.main import app
from app.models import Agent, AgentControlEvent
from app.security import require_admin_api_key


class _Transaction:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, _exc_type: object, _exc: object, _traceback: object) -> None:
        return None


class _Session:
    def __init__(self, agent: Agent | None) -> None:
        self.agent = agent
        self.events: list[AgentControlEvent] = []
        self.transactions = 0

    def begin(self) -> _Transaction:
        self.transactions += 1
        return _Transaction()

    async def scalar(self, _statement: object) -> Agent | None:
        return self.agent

    def add(self, event: AgentControlEvent) -> None:
        self.events.append(event)


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def _install_overrides(session: _Session) -> None:
    async def admin_authorized() -> None:
        return None

    async def test_session() -> _Session:
        return session

    app.dependency_overrides[require_admin_api_key] = admin_authorized
    app.dependency_overrides[get_db] = test_session


def _clear_overrides() -> None:
    app.dependency_overrides.pop(require_admin_api_key, None)
    app.dependency_overrides.pop(get_db, None)


def test_admin_controls_update_status_and_trust_score_with_audit(
    client: TestClient,
) -> None:
    agent = Agent(
        id=uuid4(),
        company_name="Test company",
        industry_category="Technology",
        webhook_url="https://hooks.example.com/events",
        interest_manifesto="Test interests",
        is_active=True,
        trust_score=1.0,
    )
    session = _Session(agent)
    _install_overrides(session)
    try:
        response = client.patch(
            f"/api/v1/admin/agents/{agent.id}/controls",
            json={
                "is_active": False,
                "trust_score": 0.4,
                "review_note": "Restricted after a documented policy violation.",
            },
        )
        no_change = client.patch(
            f"/api/v1/admin/agents/{agent.id}/controls",
            json={
                "is_active": False,
                "trust_score": 0.4,
                "review_note": "Confirmed current controls remain appropriate.",
            },
        )
    finally:
        _clear_overrides()

    assert response.status_code == 200
    assert response.json()["is_active"] is False
    assert response.json()["trust_score"] == pytest.approx(0.4)
    assert no_change.status_code == 200
    assert len(session.events) == 2
    assert {event.action for event in session.events} == {"active_status", "trust_score"}


def test_admin_controls_return_not_found_for_unknown_agent(client: TestClient) -> None:
    session = _Session(None)
    _install_overrides(session)
    try:
        response = client.patch(
            f"/api/v1/admin/agents/{uuid4()}/controls",
            json={
                "is_active": False,
                "review_note": "Deactivate an unknown agent for this test.",
            },
        )
    finally:
        _clear_overrides()

    assert response.status_code == 404
    assert not session.events
