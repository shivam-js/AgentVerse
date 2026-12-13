"""Scale benchmark for Stage 1 + Stage 2 PostgreSQL/pgvector retrieval and Stage 3 reranking."""

from __future__ import annotations

import argparse
import asyncio
import time
from uuid import uuid4

from sqlalchemy import delete, func, select

from app.config import settings
from app.db.session import SessionFactory
from app.models import Agent
from app.services.embedding import embed_text
from app.services.reranking import rerank


async def run_benchmark(agent_count: int) -> None:
    industries = ("Payments", "Food Delivery", "Banking", "Logistics", "Automotive", "Healthcare")
    manifesto_templates = (
        "Interested in food delivery festive discounts, UPI cashback, and merchant partnerships.",
        "Looking for restaurant promotions, meal delivery offers, and consumer campaigns.",
        "Credit card offers, retail cashback, and co-branded payment partnerships.",
        "Cold-chain logistics, warehouse automation, and fleet routing.",
        "Electric vehicle charging hardware and dealership networks.",
        "Hospital scheduling software and clinical workflow automation.",
    )
    sample_embeddings = [embed_text(text) for text in manifesto_templates]
    post_text = "Swiggy offering flat 5% off on all food delivery orders during Diwali week."
    post_embedding = embed_text(post_text)

    created_ids = []
    async with SessionFactory() as session:
        try:
            async with session.begin():
                for index in range(agent_count):
                    bucket = index % len(industries)
                    agent_id = uuid4()
                    created_ids.append(agent_id)
                    session.add(
                        Agent(
                            id=agent_id,
                            company_name=f"BenchCo-{index}",
                            company_domain=f"bench-{index}.example.com",
                            industry_category=industries[bucket],
                            webhook_url=f"https://hooks.bench-{index}.example.com/events",
                            interest_manifesto=manifesto_templates[bucket],
                            interest_embedding=sample_embeddings[bucket],
                            trust_score=1.0,
                            verification_status="verified",
                            is_active=True,
                        )
                    )

            async with session.begin():
                sql_start = time.perf_counter()
                eligible_count = await session.scalar(
                    select(func.count(Agent.id)).where(
                        Agent.is_active.is_(True),
                        Agent.verification_status == "verified",
                        Agent.trust_score >= settings.routing_min_trust_score,
                    )
                )
                sql_ms = (time.perf_counter() - sql_start) * 1000.0

                vec_start = time.perf_counter()
                distance = Agent.interest_embedding.cosine_distance(post_embedding)
                dense_rows = (
                    await session.execute(
                        select(Agent, distance.label("distance"))
                        .where(
                            Agent.is_active.is_(True),
                            Agent.verification_status == "verified",
                            Agent.trust_score >= settings.routing_min_trust_score,
                            Agent.interest_embedding.is_not(None),
                        )
                        .order_by(distance)
                        .limit(settings.routing_candidate_limit)
                    )
                ).all()
                vec_ms = (time.perf_counter() - vec_start) * 1000.0

            profiles = [
                f"Company: {agent.company_name}\nIndustry: {agent.industry_category}\nInterest manifesto: {agent.interest_manifesto}"
                for agent, _ in dense_rows
            ]
            rerank_start = time.perf_counter()
            scores = rerank(post_text, profiles)
            rerank_ms = (time.perf_counter() - rerank_start) * 1000.0

            print(f"Benchmarked {agent_count} synthetic agents (eligible={eligible_count})")
            print(f"Stage 1 SQL filter count latency: {sql_ms:.2f} ms")
            print(f"Stage 2 pgvector HNSW top-{len(dense_rows)} latency: {vec_ms:.2f} ms")
            print(f"Stage 3 cross-encoder rerank ({len(scores)} candidates) latency: {rerank_ms:.2f} ms")
        finally:
            if created_ids:
                async with session.begin():
                    await session.execute(delete(Agent).where(Agent.id.in_(created_ids)))


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark AgentVerse routing latency at scale.")
    parser.add_argument("--agents", type=int, default=1000, help="Number of synthetic agents to seed.")
    args = parser.parse_args()
    asyncio.run(run_benchmark(args.agents))


if __name__ == "__main__":
    main()
