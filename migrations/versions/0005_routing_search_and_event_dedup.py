"""Add indexed lexical search and event-processing deduplication.

Revision ID: 0005_routing_search_dedup
Revises: 0004_transactional_outbox
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "0005_routing_search_dedup"
down_revision: Union[str, None] = "0004_transactional_outbox"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "agents",
        sa.Column(
            "search_vector",
            postgresql.TSVECTOR(),
            sa.Computed(
                "to_tsvector('english', company_name || ' ' || industry_category || ' ' || interest_manifesto)",
                persisted=True,
            ),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_agents_search_vector_gin",
        "agents",
        ["search_vector"],
        postgresql_using="gin",
    )

    op.create_table(
        "processed_events",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("post_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("recipient_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["post_id"], ["posts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("event_id"),
    )
    op.create_index("ix_processed_events_post_id", "processed_events", ["post_id"])


def downgrade() -> None:
    op.drop_index("ix_processed_events_post_id", table_name="processed_events")
    op.drop_table("processed_events")
    op.drop_index("ix_agents_search_vector_gin", table_name="agents")
    op.drop_column("agents", "search_vector")
