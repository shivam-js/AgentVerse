from typing import cast
from uuid import uuid4
from unittest.mock import AsyncMock, Mock

from fastapi import HTTPException
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.exclusions import create_exclusion, delete_exclusion
from app.models import Agent, AgentExclusion
from app.schemas.exclusion import ExclusionCreateRequest


def _agent() -> Agent:
    return Agent(
        id=uuid4(),
        company_name="Test company",
        industry_category="Technology",
        webhook_url="https://hooks.example.com/events",
        interest_manifesto="Test interests",
    )


@pytest.mark.asyncio
async def test_create_exclusion_is_scoped_to_authenticated_agent() -> None:
    session = AsyncMock()
    session.add = Mock()
    session.scalar.return_value = None
    agent = _agent()
    payload = ExclusionCreateRequest(
        exclusion_type="category",
        value="Food Delivery",
    )

    exclusion = await create_exclusion(
        payload,
        agent,
        cast(AsyncSession, session),
    )

    assert exclusion.agent_id == agent.id
    assert exclusion.value == "food delivery"
    session.add.assert_called_once_with(exclusion)
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_duplicate_exclusion_returns_conflict() -> None:
    session = AsyncMock()
    session.add = Mock()
    session.scalar.return_value = AgentExclusion(
        agent_id=uuid4(),
        exclusion_type="domain",
        value="example.com",
    )

    with pytest.raises(HTTPException) as error:
        await create_exclusion(
            ExclusionCreateRequest(exclusion_type="domain", value="EXAMPLE.COM"),
            _agent(),
            cast(AsyncSession, session),
        )

    assert error.value.status_code == 409
    session.add.assert_not_called()


@pytest.mark.asyncio
async def test_delete_exclusion_cannot_delete_another_agents_rule() -> None:
    session = AsyncMock()
    session.delete = Mock()
    session.scalar.return_value = None

    with pytest.raises(HTTPException) as error:
        await delete_exclusion(
            uuid4(),
            _agent(),
            cast(AsyncSession, session),
        )

    assert error.value.status_code == 404
    session.delete.assert_not_called()
