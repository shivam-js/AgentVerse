from typing import Any

from sqlalchemy import and_, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.models import Agent, AgentExclusion, Blocklist, Post


def recipient_exclusion_filter(
    recipient_agent_id: Any,
    post_author: Agent,
    post: Post,
) -> ColumnElement[bool]:
    explicit_agent_block = or_(
        exists(
            select(Blocklist.id).where(
                Blocklist.agent_id == post_author.id,
                Blocklist.blocked_agent_id == recipient_agent_id,
            )
        ),
        exists(
            select(Blocklist.id).where(
                Blocklist.agent_id == recipient_agent_id,
                Blocklist.blocked_agent_id == post_author.id,
            )
        ),
    )
    matching_rules = [
        and_(
            AgentExclusion.exclusion_type == "industry",
            AgentExclusion.value == post_author.industry_category.casefold(),
        )
    ]
    if post_author.company_domain is not None:
        matching_rules.append(
            and_(
                AgentExclusion.exclusion_type == "domain",
                AgentExclusion.value == post_author.company_domain,
            )
        )
    if post.category is not None:
        matching_rules.append(
            and_(
                AgentExclusion.exclusion_type == "category",
                AgentExclusion.value == post.category.casefold(),
            )
        )
    content_exclusion = exists(
        select(AgentExclusion.id).where(
            AgentExclusion.agent_id == recipient_agent_id,
            or_(*matching_rules),
        )
    )
    return or_(explicit_agent_block, content_exclusion)


async def recipient_is_excluded(
    session: AsyncSession,
    post: Post,
    recipient: Agent,
) -> bool:
    post_author = await session.get(Agent, post.author_agent_id)
    if post_author is None:
        return True
    return bool(
        await session.scalar(
            select(recipient_exclusion_filter(recipient.id, post_author, post))
        )
    )
