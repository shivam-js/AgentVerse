from collections.abc import Iterator
from datetime import datetime, timezone
import hashlib
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest

from app.api.dependencies import get_db
from app.main import app
from app.models import Agent, ApiCredential
from app.security import get_current_agent


class _ScalarsResult:
    def __init__(self, values: list[ApiCredential]) -> None:
        self.values = values

    def all(self) -> list[ApiCredential]:
        return self.values


class _Session:
    def __init__(self, credentials: list[ApiCredential]) -> None:
        self.credentials = credentials
        self.added: list[ApiCredential] = []
        self.commits = 0

    async def scalars(self, _statement: object) -> _ScalarsResult:
        return _ScalarsResult(self.credentials)

    def add(self, credential: ApiCredential) -> None:
        self.added.append(credential)

    async def commit(self) -> None:
        self.commits += 1


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def _agent(agent_id: UUID) -> Agent:
    return Agent(
        id=agent_id,
        company_name="Test company",
        industry_category="Technology",
        webhook_url="https://hooks.example.com/events",
        interest_manifesto="Test interests",
        is_active=True,
    )


def _install_overrides(agent: Agent, session: _Session) -> None:
    async def authenticated_agent() -> Agent:
        return agent

    async def test_session() -> _Session:
        return session

    app.dependency_overrides[get_current_agent] = authenticated_agent
    app.dependency_overrides[get_db] = test_session


def _clear_overrides() -> None:
    app.dependency_overrides.pop(get_current_agent, None)
    app.dependency_overrides.pop(get_db, None)


def test_credential_rotation_revokes_active_keys_and_returns_new_key(client: TestClient) -> None:
    agent_id = uuid4()
    now = datetime.now(timezone.utc)
    active_credentials = [
        ApiCredential(
            id=uuid4(),
            agent_id=agent_id,
            key_hash=hashlib.sha256(f"old-key-{index}".encode()).hexdigest(),
            created_at=now,
        )
        for index in range(2)
    ]
    session = _Session(active_credentials)
    _install_overrides(_agent(agent_id), session)
    try:
        response = client.post("/api/v1/agents/me/credentials/rotate")
    finally:
        _clear_overrides()

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["pragma"] == "no-cache"
    api_key = response.json()["api_key"]
    assert api_key.startswith("av_")
    assert all(credential.revoked_at is not None for credential in active_credentials)
    assert len(session.added) == 1
    assert session.added[0].agent_id == agent_id
    assert session.added[0].key_hash == hashlib.sha256(api_key.encode()).hexdigest()
    assert session.commits == 1


def test_credential_rotation_fails_without_active_keys(client: TestClient) -> None:
    agent_id = uuid4()
    session = _Session([])
    _install_overrides(_agent(agent_id), session)
    try:
        response = client.post("/api/v1/agents/me/credentials/rotate")
    finally:
        _clear_overrides()

    assert response.status_code == 401
    assert session.added == []
    assert session.commits == 0
