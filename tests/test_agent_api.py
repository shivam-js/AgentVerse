import asyncio

from fastapi.testclient import TestClient
from fastapi import HTTPException
import pytest

from app.models import Agent
from app.main import app
from app.security import get_verified_agent


client = TestClient(app)


def test_agent_profile_requires_bearer_api_key() -> None:
    response = client.get("/api/v1/agents/me")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_admin_review_requires_admin_api_key() -> None:
    response = client.post(
        "/api/v1/admin/agents/00000000-0000-0000-0000-000000000001/verification",
        json={"decision": "approve", "review_note": "Identity evidence was reviewed."},
    )

    assert response.status_code == 401


def test_unverified_agents_cannot_use_verified_agent_actions() -> None:
    agent = Agent(
        company_name="Example Company",
        industry_category="Technology",
        webhook_url="https://hooks.example.com/events",
        interest_manifesto="Interested in payment partnerships.",
        verification_status="pending_verification",
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(get_verified_agent(agent))
    assert error.value.status_code == 403
