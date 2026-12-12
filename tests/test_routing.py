from collections.abc import Sequence
from typing import cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from app.config import settings
from app.models import Agent, Post
from app.services.routing import (
    Candidate,
    RoutingResult,
    _eligibility_filters,
    _retrieve_candidates,
)
from app.workers import routing_consumer


class _Result:
    def __init__(self, rows: Sequence[tuple[object, ...]]) -> None:
        self._rows = rows

    def all(self) -> Sequence[tuple[object, ...]]:
        return self._rows


class _Session:
    def __init__(self, results: Sequence[_Result], author: Agent | None = None) -> None:
        self._results = iter(results)
        self.author = author
        self.statements: list[object] = []

    async def execute(self, statement: object) -> _Result:
        self.statements.append(statement)
        return next(self._results)

    async def get(self, _model: object, _agent_id: UUID) -> Agent | None:
        return self.author


class _Redis:
    def __init__(self, delivery_count: int = 1) -> None:
        self.delivery_count = delivery_count
        self.acknowledgments: list[tuple[str, str, str]] = []
        self.additions: list[tuple[str, dict[str, str]]] = []

    async def xpending_range(self, *_args: object, **_kwargs: object) -> list[dict[str, int]]:
        return [{"times_delivered": self.delivery_count}]

    async def xack(self, stream: str, group: str, message_id: str) -> int:
        self.acknowledgments.append((stream, group, message_id))
        return 1

    async def xadd(self, stream: str, fields: dict[str, str]) -> str:
        self.additions.append((stream, fields))
        return "2-0"


def _agent(agent_id: UUID) -> Agent:
    return Agent(
        id=agent_id,
        company_name="Test company",
        industry_category="Technology",
        webhook_url="https://hooks.example.com/events",
        interest_manifesto="Interested in business partnerships.",
    )


@pytest.mark.asyncio
async def test_candidate_retrieval_fuses_dense_lexical_and_subscription_signals() -> None:
    dense_only = _agent(uuid4())
    dense_and_lexical = _agent(uuid4())
    lexical_and_subscription = _agent(uuid4())
    author = _agent(uuid4())
    session = _Session(
        [
            _Result([(dense_only, 0.1), (dense_and_lexical, 0.2)]),
            _Result([(dense_and_lexical, 0.4), (lexical_and_subscription, 0.3)]),
            _Result([(lexical_and_subscription, 2)]),
            _Result([(lexical_and_subscription.id, "payment partnerships")]),
        ],
        author=author,
    )

    candidates = await _retrieve_candidates(
        cast(AsyncSession, session),
        Post(author_agent_id=author.id, title="Test", content="Test"),
        "Payment partnerships for technology companies",
        [0.0] * 384,
    )

    assert [candidate.agent.id for candidate in candidates] == [
        lexical_and_subscription.id,
        dense_and_lexical.id,
        dense_only.id,
    ]
    assert candidates[0].subscription_topics == ["payment partnerships"]
    assert candidates[0].subscription_match is True
    assert candidates[0].lexical_score == pytest.approx(0.3)
    assert candidates[1].vector_score == pytest.approx(0.8)
    assert candidates[1].lexical_score == pytest.approx(0.4)


@pytest.mark.asyncio
async def test_prior_category_engagement_adds_a_bounded_retrieval_signal() -> None:
    engaged_agent = _agent(uuid4())
    author = _agent(uuid4())
    session = _Session(
        [
            _Result([]),
            _Result([]),
            _Result([]),
            _Result([(engaged_agent, 3)]),
            _Result([]),
        ],
        author=author,
    )

    candidates = await _retrieve_candidates(
        cast(AsyncSession, session),
        Post(
            author_agent_id=author.id,
            title="Test",
            category="Food Delivery",
            content="Test",
        ),
        "Food delivery partnership",
        [0.0] * 384,
    )

    assert [candidate.agent.id for candidate in candidates] == [engaged_agent.id]
    assert candidates[0].engagement_rank == 1
    assert candidates[0].retrieval_score == pytest.approx(1 / 61)

    engagement_query = session.statements[3].compile(dialect=postgresql.dialect())
    assert "engaged_at" in str(engagement_query)
    assert "feedback_relevant" in str(engagement_query)
    assert 3 in engagement_query.params.values()


def test_subscription_match_is_a_soft_candidate_signal() -> None:
    candidate = Candidate(agent=_agent(uuid4()), has_subscription_match=True)

    assert candidate.subscription_match is True
    assert candidate.retrieval_score > 0
    assert candidate.vector_score is None
    assert candidate.lexical_score is None


def test_recipient_eligibility_enforces_configured_trust_threshold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "routing_min_trust_score", 0.65)
    author = _agent(uuid4())
    author.company_domain = "example.com"
    post = Post(author_agent_id=author.id, title="Test", category="finance", content="Test")
    statement = select(Agent.id).where(*_eligibility_filters(author, post))
    compiled = statement.compile(dialect=postgresql.dialect())

    assert 0.65 in compiled.params.values()
    assert "agent_exclusions" in str(compiled)
    assert "blocklists" in str(compiled)
    assert {"example.com", "technology", "finance"}.issubset(set(compiled.params.values()))


@pytest.mark.asyncio
async def test_consumer_acknowledges_after_successful_routing(monkeypatch: pytest.MonkeyPatch) -> None:
    redis = _Redis()

    async def route(_event_id: UUID, _payload: dict[str, object]) -> RoutingResult:
        return RoutingResult(duplicate=False, candidate_count=3, recipient_count=1)

    monkeypatch.setattr(routing_consumer, "route_published_post", route)
    await routing_consumer.process_message(
        cast(Redis, redis),
        "1-0",
        {"event_id": str(uuid4()), "event_type": "post.published", "payload": '{"post_id":"abc"}'},
    )

    assert redis.acknowledgments == [
        (settings.event_stream_name, settings.routing_consumer_group, "1-0")
    ]
    assert redis.additions == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("delivery_count", "should_dead_letter"),
    [(1, False), (settings.routing_max_delivery_attempts, True)],
)
async def test_invalid_events_are_retried_then_dead_lettered(
    delivery_count: int,
    should_dead_letter: bool,
) -> None:
    redis = _Redis(delivery_count)
    message = {
        "event_id": str(uuid4()),
        "event_type": "unsupported.event",
        "payload": "{}",
    }

    await routing_consumer.process_message(cast(Redis, redis), "3-0", message)

    assert bool(redis.additions) is should_dead_letter
    assert bool(redis.acknowledgments) is should_dead_letter
    if should_dead_letter:
        stream, fields = redis.additions[0]
        assert stream == settings.dead_letter_stream_name
        assert fields["source_message_id"] == "3-0"
        assert fields["delivery_count"] == str(delivery_count)
