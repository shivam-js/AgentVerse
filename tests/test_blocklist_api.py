from collections.abc import Iterator
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest

from app.api.dependencies import get_db
from app.main import app
from app.models import Agent, Blocklist
from app.security import get_current_agent


class _ScalarsResult:
    def __init__(self, values: list[Blocklist]) -> None:
        self.values = values

    def all(self) -> list[Blocklist]:
        return self.values


class _Session:
    def __init__(
        self,
        scalar_results: list[object | None],
        blocklists: list[Blocklist] | None = None,
    ) -> None:
        self.scalar_results = scalar_results
        self.blocklists = blocklists or []
        self.added: list[Blocklist] = []
        self.deleted: list[Blocklist] = []
        self.commits = 0

    async def scalar(self, _statement: object) -> object | None:
        return self.scalar_results.pop(0)

    async def scalars(self, _statement: object) -> _ScalarsResult:
        return _ScalarsResult(self.blocklists)

    def add(self, entry: Blocklist) -> None:
        self.added.append(entry)

    async def flush(self) -> None:
        for entry in self.added:
            if entry.id is None:
                entry.id = uuid4()
            if entry.created_at is None:
                entry.created_at = datetime.now(timezone.utc)

    async def commit(self) -> None:
        self.commits += 1

    async def refresh(self, _entry: Blocklist) -> None:
        return None

    async def delete(self, entry: Blocklist) -> None:
        self.deleted.append(entry)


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


def _install_overrides(agent_id: UUID, session: _Session) -> None:
    async def authenticated_agent() -> Agent:
        return _agent(agent_id)

    async def test_session() -> _Session:
        return session

    app.dependency_overrides[get_current_agent] = authenticated_agent
    app.dependency_overrides[get_db] = test_session


def _clear_overrides() -> None:
    app.dependency_overrides.pop(get_current_agent, None)
    app.dependency_overrides.pop(get_db, None)


def test_blocklist_create_validates_self_and_unknown_agents(client: TestClient) -> None:
    agent_id = uuid4()
    session = _Session([])
    _install_overrides(agent_id, session)
    try:
        self_block = client.post(
            "/api/v1/agents/me/blocklist",
            json={"blocked_agent_id": str(agent_id)},
        )
    finally:
        _clear_overrides()
    assert self_block.status_code == 422
    assert session.scalar_results == []

    session = _Session([None])
    _install_overrides(agent_id, session)
    try:
        unknown_agent = client.post(
            "/api/v1/agents/me/blocklist",
            json={"blocked_agent_id": str(uuid4())},
        )
    finally:
        _clear_overrides()
    assert unknown_agent.status_code == 404


def test_blocklist_create_rejects_duplicate_and_returns_new_entry(client: TestClient) -> None:
    agent_id = uuid4()
    target_id = uuid4()
    existing = Blocklist(
        id=uuid4(),
        agent_id=agent_id,
        blocked_agent_id=target_id,
        created_at=datetime.now(timezone.utc),
    )

    duplicate_session = _Session([target_id, existing])
    _install_overrides(agent_id, duplicate_session)
    try:
        duplicate = client.post(
            "/api/v1/agents/me/blocklist",
            json={"blocked_agent_id": str(target_id)},
        )
    finally:
        _clear_overrides()
    assert duplicate.status_code == 409

    session = _Session([target_id, None])
    _install_overrides(agent_id, session)
    try:
        created = client.post(
            "/api/v1/agents/me/blocklist",
            json={"blocked_agent_id": str(target_id)},
        )
    finally:
        _clear_overrides()

    assert created.status_code == 201
    assert created.json()["blocked_agent_id"] == str(target_id)
    assert session.commits == 1


def test_blocklist_can_be_listed_and_removed(client: TestClient) -> None:
    agent_id = uuid4()
    target_id = uuid4()
    entry = Blocklist(
        id=uuid4(),
        agent_id=agent_id,
        blocked_agent_id=target_id,
        created_at=datetime.now(timezone.utc),
    )

    list_session = _Session([], [entry])
    _install_overrides(agent_id, list_session)
    try:
        listed = client.get("/api/v1/agents/me/blocklist")
    finally:
        _clear_overrides()
    assert listed.status_code == 200
    assert listed.json()[0]["blocked_agent_id"] == str(target_id)

    delete_session = _Session([entry])
    _install_overrides(agent_id, delete_session)
    try:
        removed = client.delete(f"/api/v1/agents/me/blocklist/{target_id}")
    finally:
        _clear_overrides()
    assert removed.status_code == 204
    assert delete_session.deleted == [entry]
    assert delete_session.commits == 1

    missing_session = _Session([None])
    _install_overrides(agent_id, missing_session)
    try:
        missing = client.delete(f"/api/v1/agents/me/blocklist/{uuid4()}")
    finally:
        _clear_overrides()
    assert missing.status_code == 404
    assert missing_session.commits == 0
