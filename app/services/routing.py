import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.session import SessionFactory
from app.models import Agent, Post, ProcessedEvent, RoutingLog, Subscription, WebhookDelivery
from app.services.embedding import embed_text
from app.services.exclusions import recipient_exclusion_filter
from app.services.reranking import rerank


POST_PUBLISHED_EVENT = "post.published"
ENGAGEMENT_HISTORY_DAYS = 90
MIN_CATEGORY_POSITIVE_OUTCOMES = 3


class PermanentRoutingError(ValueError):
    pass


@dataclass
class Candidate:
    agent: Agent
    vector_score: float | None = None
    lexical_score: float | None = None
    dense_rank: int | None = None
    lexical_rank: int | None = None
    engagement_rank: int | None = None
    subscription_topics: list[str] = field(default_factory=list)
    has_subscription_match: bool = False

    @property
    def subscription_match(self) -> bool:
        return self.has_subscription_match or bool(self.subscription_topics)

    @property
    def retrieval_score(self) -> float:
        score = 0.0
        if self.dense_rank is not None:
            score += 1.0 / (60 + self.dense_rank)
        if self.lexical_rank is not None:
            score += 1.0 / (60 + self.lexical_rank)
        if self.engagement_rank is not None:
            score += 1.0 / (60 + self.engagement_rank)
        if self.subscription_match:
            score += 1.0 / 60
        return score


@dataclass(frozen=True)
class RoutingResult:
    duplicate: bool
    candidate_count: int
    recipient_count: int


def _eligibility_filters(post_author: Agent, post: Post) -> tuple[Any, ...]:
    return (
        Agent.id != post_author.id,
        Agent.is_active.is_(True),
        Agent.verification_status == "verified",
        Agent.trust_score >= settings.routing_min_trust_score,
        ~recipient_exclusion_filter(Agent.id, post_author, post),
    )


async def _retrieve_candidates(
    session: AsyncSession,
    post: Post,
    post_text: str,
    post_embedding: list[float],
) -> list[Candidate]:
    post_author = await session.get(Agent, post.author_agent_id)
    if post_author is None:
        raise PermanentRoutingError(f"Author agent {post.author_agent_id} no longer exists")
    eligible = _eligibility_filters(post_author, post)
    candidates: dict[UUID, Candidate] = {}
    limit = settings.routing_candidate_limit
    distance = Agent.interest_embedding.cosine_distance(post_embedding)

    dense_results = await session.execute(
        select(Agent, distance.label("distance"))
        .where(*eligible, Agent.interest_embedding.is_not(None))
        .order_by(distance)
        .limit(limit)
    )
    for rank, (agent, cosine_distance) in enumerate(dense_results.all(), start=1):
        candidate = candidates.setdefault(agent.id, Candidate(agent=agent))
        candidate.vector_score = max(-1.0, min(1.0, 1.0 - float(cosine_distance)))
        candidate.dense_rank = rank

    text_query = func.plainto_tsquery("english", post_text)
    lexical_results = await session.execute(
        select(Agent, func.ts_rank(Agent.search_vector, text_query).label("lexical_score"))
        .where(*eligible, Agent.search_vector.op("@@")(text_query))
        .order_by(func.ts_rank(Agent.search_vector, text_query).desc())
        .limit(limit)
    )
    for rank, (agent, lexical_score) in enumerate(lexical_results.all(), start=1):
        candidate = candidates.setdefault(agent.id, Candidate(agent=agent))
        candidate.lexical_score = float(lexical_score)
        candidate.lexical_rank = rank

    subscription_results = await session.execute(
        select(Agent, func.count(Subscription.id).label("match_count"))
        .join(Subscription, Subscription.agent_id == Agent.id)
        .where(
            *eligible,
            Subscription.is_active.is_(True),
            func.strpos(func.lower(post_text), func.lower(Subscription.topic)) > 0,
        )
        .group_by(Agent.id)
        .order_by(func.count(Subscription.id).desc(), Agent.id)
        .limit(limit)
    )
    for agent, _match_count in subscription_results.all():
        candidate = candidates.setdefault(agent.id, Candidate(agent=agent))
        candidate.has_subscription_match = True

    if post.category:
        positive_outcomes = func.count(RoutingLog.id).label("positive_outcomes")
        engagement_results = await session.execute(
            select(Agent, positive_outcomes)
            .join(RoutingLog, RoutingLog.target_agent_id == Agent.id)
            .join(Post, Post.id == RoutingLog.post_id)
            .outerjoin(
                WebhookDelivery,
                and_(
                    WebhookDelivery.post_id == RoutingLog.post_id,
                    WebhookDelivery.target_agent_id == RoutingLog.target_agent_id,
                    WebhookDelivery.status == "DELIVERED",
                ),
            )
            .where(
                *eligible,
                RoutingLog.status == "SELECTED_FOR_DELIVERY",
                RoutingLog.created_at
                >= datetime.now(timezone.utc) - timedelta(days=ENGAGEMENT_HISTORY_DAYS),
                Post.id != post.id,
                func.lower(Post.category) == post.category.strip().lower(),
                or_(
                    WebhookDelivery.feedback_relevant.is_(True),
                    and_(
                        WebhookDelivery.feedback_relevant.is_(None),
                        RoutingLog.engaged_at.is_not(None),
                    ),
                ),
            )
            .group_by(Agent.id)
            .having(positive_outcomes >= MIN_CATEGORY_POSITIVE_OUTCOMES)
            .order_by(positive_outcomes.desc(), Agent.id)
            .limit(limit)
        )
        for rank, (agent, _positive_outcome_count) in enumerate(
            engagement_results.all(),
            start=1,
        ):
            candidate = candidates.setdefault(agent.id, Candidate(agent=agent))
            candidate.engagement_rank = rank

    ranked = sorted(
        candidates.values(),
        key=lambda candidate: (-candidate.retrieval_score, str(candidate.agent.id)),
    )
    selected = ranked[:limit]
    if not selected:
        return []

    agent_ids = [candidate.agent.id for candidate in selected]
    subscription_rows = await session.execute(
        select(Subscription.agent_id, Subscription.topic)
        .where(Subscription.agent_id.in_(agent_ids), Subscription.is_active.is_(True))
        .order_by(Subscription.topic)
    )
    all_topics: dict[UUID, list[str]] = {}
    for agent_id, topic in subscription_rows.all():
        all_topics.setdefault(agent_id, []).append(topic)

    for candidate in selected:
        candidate.subscription_topics = all_topics.get(candidate.agent.id, [])

    return selected


def _profile_text(candidate: Candidate) -> str:
    profile = (
        f"Company: {candidate.agent.company_name}\n"
        f"Industry: {candidate.agent.industry_category}\n"
        f"Interest manifesto: {candidate.agent.interest_manifesto}"
    )
    if candidate.subscription_topics:
        profile += "\nSubscribed topics: " + "; ".join(candidate.subscription_topics[:10])
    return profile


async def route_published_post(event_id: UUID, payload: dict[str, Any]) -> RoutingResult:
    try:
        post_id = UUID(str(payload["post_id"]))
    except (KeyError, ValueError, TypeError) as error:
        raise PermanentRoutingError("post.published event has an invalid post_id") from error

    async with SessionFactory() as session:
        async with session.begin():
            post = await session.scalar(
                select(Post).where(Post.id == post_id).with_for_update()
            )
            if post is None:
                raise PermanentRoutingError(f"Post {post_id} no longer exists")

            processed = await session.get(ProcessedEvent, event_id)
            if processed is not None:
                processed.duplicate_count += 1
                return RoutingResult(
                    duplicate=True,
                    candidate_count=processed.candidate_count,
                    recipient_count=processed.recipient_count,
                )

            now = datetime.now(timezone.utc)
            if post.expires_at is not None and post.expires_at <= now:
                session.add(
                    ProcessedEvent(
                        event_id=event_id,
                        post_id=post.id,
                        candidate_count=0,
                        recipient_count=0,
                    )
                )
                return RoutingResult(duplicate=False, candidate_count=0, recipient_count=0)

            post_text = "\n".join(part for part in (post.title, post.category, post.content) if part)
            sql_start = time.perf_counter()
            post_embedding = await run_in_threadpool(embed_text, post_text)
            post.post_embedding = post_embedding
            stage_sql_ms = (time.perf_counter() - sql_start) * 1000.0

            retrieval_start = time.perf_counter()
            candidates = await _retrieve_candidates(
                session,
                post,
                post_text,
                post_embedding,
            )
            stage_retrieval_ms = (time.perf_counter() - retrieval_start) * 1000.0

            profiles = [_profile_text(candidate) for candidate in candidates]
            rerank_start = time.perf_counter()
            scores = await run_in_threadpool(rerank, post_text, profiles)
            stage_rerank_ms = (time.perf_counter() - rerank_start) * 1000.0
            ranked_candidates = sorted(
                zip(candidates, scores),
                key=lambda pair: (-pair[1], str(pair[0].agent.id)),
            )
            selected = [
                (candidate, score)
                for candidate, score in ranked_candidates
                if score >= settings.routing_score_threshold
            ][: settings.routing_max_recipients]
            selected_ids = {candidate.agent.id for candidate, _ in selected}
            score_by_agent_id = {
                candidate.agent.id: score
                for candidate, score in ranked_candidates
            }

            session.add_all(
                [
                    RoutingLog(
                        post_id=post.id,
                        target_agent_id=candidate.agent.id,
                        vector_score=candidate.vector_score,
                        lexical_score=candidate.lexical_score,
                        rerank_score=score_by_agent_id[candidate.agent.id],
                        status=(
                            "SELECTED_FOR_DELIVERY"
                            if candidate.agent.id in selected_ids
                            else (
                                "BELOW_THRESHOLD"
                                if score_by_agent_id[candidate.agent.id] < settings.routing_score_threshold
                                else "RANKED_OUT"
                            )
                        ),
                    )
                    for candidate in candidates
                ]
            )
            session.add_all(
                [
                    WebhookDelivery(
                        post_id=post.id,
                        target_agent_id=candidate.agent.id,
                        status="PENDING",
                    )
                    for candidate, _ in selected
                ]
            )
            session.add(
                ProcessedEvent(
                    event_id=event_id,
                    post_id=post.id,
                    candidate_count=len(candidates),
                    recipient_count=len(selected),
                    stage_sql_ms=stage_sql_ms,
                    stage_retrieval_ms=stage_retrieval_ms,
                    stage_rerank_ms=stage_rerank_ms,
                )
            )

            return RoutingResult(
                duplicate=False,
                candidate_count=len(candidates),
                recipient_count=len(selected),
            )
