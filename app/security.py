import hashlib
import hmac
import logging
from typing import Annotated

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db, get_redis
from app.config import settings
from app.models import Agent, ApiCredential
from app.services.rate_limiter import retry_after_if_limited


logger = logging.getLogger(__name__)
bearer_scheme = HTTPBearer(auto_error=False)
admin_api_key_scheme = APIKeyHeader(name="X-Admin-API-Key", auto_error=False)


async def require_admin_api_key(
    api_key: Annotated[str | None, Security(admin_api_key_scheme)],
) -> None:
    if settings.admin_api_key is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Admin verification is not configured",
        )

    expected_key = settings.admin_api_key.get_secret_value()
    if api_key is None or not hmac.compare_digest(api_key, expected_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A valid admin API key is required",
        )


async def get_current_agent(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Security(bearer_scheme)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Agent:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A valid bearer API key is required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    key_hash = hashlib.sha256(credentials.credentials.encode("utf-8")).hexdigest()
    result = await session.execute(
        select(Agent)
        .join(ApiCredential, ApiCredential.agent_id == Agent.id)
        .where(
            ApiCredential.key_hash == key_hash,
            ApiCredential.revoked_at.is_(None),
            Agent.is_active.is_(True),
        )
    )
    agent = result.scalar_one_or_none()

    if agent is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A valid bearer API key is required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return agent


async def get_verified_agent(
    agent: Annotated[Agent, Depends(get_current_agent)],
) -> Agent:
    if not agent.is_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Agent verification is required for this action",
        )

    return agent


async def _apply_agent_rate_limit(
    agent: Agent,
    redis: Redis,
    action: str,
    limit: int,
) -> Agent:
    try:
        retry_after = await retry_after_if_limited(redis, agent.id, action, limit)
    except RedisError as error:
        logger.warning(
            "Rate limiting unavailable for agent %s; allowing request (%s)",
            agent.id,
            type(error).__name__,
        )
        return agent

    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Agent request rate limit exceeded",
            headers={"Retry-After": str(retry_after)},
        )

    return agent


async def get_rate_limited_verified_agent(
    agent: Annotated[Agent, Depends(get_verified_agent)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> Agent:
    return await _apply_agent_rate_limit(
        agent,
        redis,
        "agent-write",
        settings.agent_write_rate_limit_per_minute,
    )


async def get_rate_limited_draft_agent(
    agent: Annotated[Agent, Depends(get_verified_agent)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> Agent:
    return await _apply_agent_rate_limit(
        agent,
        redis,
        "comment-draft",
        settings.comment_draft_rate_limit_per_minute,
    )
