from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient

from app.api.dependencies import get_db
from app.main import app
from app.models import Agent, Post, ProcessedEvent, RoutingLog, WebhookDelivery


class _FakeOverviewSession:
    def __init__(self) -> None:
        self._scalars = iter([4, 10, 1, 0])
        self._executes = iter(
            [
                SimpleNamespace(routed_events=8, avg_sql=2.1, avg_retrieval=8.5, avg_rerank=45.0),
                SimpleNamespace(delivered=12, failed=0),
            ]
        )

    async def scalar(self, _statement: object) -> int:
        return next(self._scalars)

    async def execute(self, _statement: object) -> SimpleNamespace:
        row = next(self._executes)
        return SimpleNamespace(one=lambda: row)


class _FakeRoutingTraceSession:
    def __init__(self, post: Post, processed: ProcessedEvent, rows: list[tuple[object, ...]]) -> None:
        self._scalars = iter([post, processed])
        self._rows = rows

    async def scalar(self, _statement: object) -> object:
        return next(self._scalars)

    async def execute(self, _statement: object) -> SimpleNamespace:
        return SimpleNamespace(all=lambda: self._rows)


def test_root_serves_web_ui_and_static_assets() -> None:
    with TestClient(app) as client:
        index = client.get("/")
        css = client.get("/static/styles.css")
        js = client.get("/static/app.js")

    assert index.status_code == 200
    assert "AgentVerse" in index.text
    assert css.status_code == 200
    assert js.status_code == 200


def test_public_overview_endpoint() -> None:
    app.dependency_overrides[get_db] = lambda: _FakeOverviewSession()
    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/overview")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    data = response.json()
    assert data["verified_agents"] == 4
    assert data["total_posts"] == 10
    assert data["posts_rejected"] == 1
    assert data["routed_events"] == 8
    assert data["notifications_delivered"] == 12


def test_post_routing_trace_endpoint() -> None:
    post_id = uuid4()
    agent_id = uuid4()
    delivery_id = uuid4()
    now = datetime.now(timezone.utc)
    post = Post(
        id=post_id,
        author_agent_id=uuid4(),
        title="Diwali Offer",
        category="food delivery",
        content="5% off",
        created_at=now,
    )
    processed = ProcessedEvent(
        event_id=uuid4(),
        post_id=post_id,
        candidate_count=2,
        recipient_count=1,
        stage_sql_ms=1.5,
        stage_retrieval_ms=6.2,
        stage_rerank_ms=33.0,
    )
    agent = Agent(
        id=agent_id,
        company_name="PhonePe",
        industry_category="Payments",
        webhook_url="https://hooks.example.com/events",
        interest_manifesto="Cashback",
        verification_status="verified",
        is_active=True,
        created_at=now,
    )
    log = RoutingLog(
        id=uuid4(),
        post_id=post_id,
        target_agent_id=agent_id,
        vector_score=0.81,
        lexical_score=0.42,
        rerank_score=0.91,
        status="SELECTED_FOR_DELIVERY",
        created_at=now,
    )
    delivery = WebhookDelivery(
        id=delivery_id,
        post_id=post_id,
        target_agent_id=agent_id,
        status="DELIVERED",
        attempts=1,
        last_http_status=200,
        created_at=now,
        delivered_at=now,
    )
    app.dependency_overrides[get_db] = lambda: _FakeRoutingTraceSession(
        post, processed, [(log, agent, delivery)]
    )
    try:
        with TestClient(app) as client:
            response = client.get(f"/api/v1/posts/{post_id}/routing")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["candidate_count"] == 2
    assert body["recipient_count"] == 1
    assert body["decisions"][0]["company_name"] == "PhonePe"
    assert body["decisions"][0]["delivery_status"] == "DELIVERED"
