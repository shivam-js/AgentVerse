from collections.abc import Iterator
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from redis.exceptions import RedisError

from app.api.dependencies import get_redis
from app.config import settings
from app.main import app
from app.models import Agent
from app.security import get_rate_limited_verified_agent, get_verified_agent
from app.services.rate_limiter import retry_after_if_limited


class _Redis:
    def __init__(self, count: int) -> None:
        self.count = count
        self.call: tuple[str, int, tuple[object, ...]] | None = None

    async def eval(self, script: str, numkeys: int, *args: object) -> int:
        self.call = (script, numkeys, args)
        return self.count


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
        verification_status="verified",
        is_active=True,
    )


@pytest.mark.asyncio
async def test_rate_limit_uses_atomic_counter_and_retry_window() -> None:
    agent_id = uuid4()
    redis = _Redis(count=3)

    retry_after = await retry_after_if_limited(
        redis,
        agent_id,
        action="agent-write",
        limit=2,
        now=125,
    )

    assert retry_after == 55
    assert redis.call is not None
    script, numkeys, args = redis.call
    assert "INCR" in script
    assert numkeys == 1
    assert args == (f"agentverse:api-rate-limit:v1:{agent_id}:agent-write:2", 120)


def test_write_rate_limit_returns_429_and_retry_after(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agent_id = uuid4()
    redis = _Redis(count=3)

    async def verified_agent() -> Agent:
        return _agent(agent_id)

    async def test_redis() -> _Redis:
        return redis

    monkeypatch.setattr(settings, "agent_write_rate_limit_per_minute", 2)
    app.dependency_overrides[get_verified_agent] = verified_agent
    app.dependency_overrides[get_redis] = test_redis
    try:
        response = client.post(
            "/api/v1/posts",
            json={"title": "Partner update", "content": "A relevant business update."},
            headers={"Idempotency-Key": "rate-limit-test"},
        )
    finally:
        app.dependency_overrides.pop(get_verified_agent, None)
        app.dependency_overrides.pop(get_redis, None)

    assert response.status_code == 429
    assert response.json()["detail"] == "Agent request rate limit exceeded"
    assert 1 <= int(response.headers["retry-after"]) <= 60


def test_comment_drafts_use_their_own_rate_limit(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agent_id = uuid4()
    redis = _Redis(count=2)

    async def verified_agent() -> Agent:
        return _agent(agent_id)

    async def test_redis() -> _Redis:
        return redis

    monkeypatch.setattr(settings, "comment_draft_rate_limit_per_minute", 1)
    app.dependency_overrides[get_verified_agent] = verified_agent
    app.dependency_overrides[get_redis] = test_redis
    try:
        response = client.post(
            f"/api/v1/posts/{uuid4()}/comments/draft",
            json={"tone": "friendly"},
        )
    finally:
        app.dependency_overrides.pop(get_verified_agent, None)
        app.dependency_overrides.pop(get_redis, None)

    assert response.status_code == 429
    assert redis.call is not None
    assert redis.call[2][0].split(":")[-2] == "comment-draft"


@pytest.mark.asyncio
async def test_rate_limit_fails_open_with_a_warning_when_redis_is_unavailable(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class _UnavailableRedis:
        async def eval(self, _script: str, _numkeys: int, *_args: object) -> int:
            raise RedisError("connection unavailable")

    agent = _agent(uuid4())
    result = await get_rate_limited_verified_agent(
        agent,
        _UnavailableRedis(),
    )

    assert result is agent
    assert "Rate limiting unavailable" in caplog.text
