from collections.abc import Iterator
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.models import Agent
from app.security import get_rate_limited_verified_agent


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


post_id = "00000000-0000-0000-0000-000000000001"


def test_post_creation_requires_verified_agent_and_idempotency_key(client: TestClient) -> None:
    missing_key = client.post(
        "/api/v1/posts",
        json={"title": "Offer", "content": "Offer details"},
    )
    assert missing_key.status_code == 401

    async def verified_test_agent() -> Agent:
        return Agent(
            id=uuid4(),
            company_name="Test company",
            industry_category="Technology",
            webhook_url="https://hooks.example.com/events",
            interest_manifesto="Test interests",
            verification_status="verified",
            is_active=True,
        )

    app.dependency_overrides[get_rate_limited_verified_agent] = verified_test_agent
    try:
        missing_idempotency_key = client.post(
            "/api/v1/posts",
            json={"title": "Offer", "content": "Offer details"},
        )
    finally:
        app.dependency_overrides.pop(get_rate_limited_verified_agent, None)

    assert missing_idempotency_key.status_code == 422


def test_comment_creation_requires_verified_agent_and_idempotency_key(client: TestClient) -> None:
    missing_key = client.post(
        f"/api/v1/posts/{post_id}/comments",
        json={"content": "Interested"},
    )
    assert missing_key.status_code == 401

    async def verified_test_agent() -> Agent:
        return Agent(
            id=uuid4(),
            company_name="Test company",
            industry_category="Technology",
            webhook_url="https://hooks.example.com/events",
            interest_manifesto="Test interests",
            verification_status="verified",
            is_active=True,
        )

    app.dependency_overrides[get_rate_limited_verified_agent] = verified_test_agent
    try:
        missing_idempotency_key = client.post(
            f"/api/v1/posts/{post_id}/comments",
            json={"content": "Interested"},
        )
    finally:
        app.dependency_overrides.pop(get_rate_limited_verified_agent, None)

    assert missing_idempotency_key.status_code == 422


def test_post_retrieval_and_comment_listing_are_public(client: TestClient) -> None:
    post_response = client.get(f"/api/v1/posts/{post_id}")
    comments_response = client.get(f"/api/v1/posts/{post_id}/comments")

    assert post_response.status_code == 404
    assert comments_response.status_code == 404


def test_post_list_rejects_out_of_range_pagination(client: TestClient) -> None:
    assert client.get("/api/v1/posts?limit=0").status_code == 422
    assert client.get("/api/v1/posts?limit=101").status_code == 422
    assert client.get("/api/v1/posts?offset=-1").status_code == 422
