"""Add webhook circuit breakers, moderation events, and routing stage metrics.

Revision ID: 0010_circuit_observability
Revises: 0009_agent_content_exclusions
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0010_circuit_observability"
down_revision: Union[str, None] = "0009_agent_content_exclusions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "processed_events",
        sa.Column("duplicate_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column("processed_events", sa.Column("stage_sql_ms", sa.Float(), nullable=True))
    op.add_column("processed_events", sa.Column("stage_retrieval_ms", sa.Float(), nullable=True))
    op.add_column("processed_events", sa.Column("stage_rerank_ms", sa.Float(), nullable=True))

    op.create_table(
        "webhook_circuit_breakers",
        sa.Column("agent_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("state", sa.String(length=20), server_default=sa.text("'CLOSED'"), nullable=False),
        sa.Column(
            "consecutive_failures",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_probe_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("agent_id"),
    )

    op.create_table(
        "moderation_events",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("agent_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("content_type", sa.String(length=20), nullable=False),
        sa.Column("decision", sa.String(length=20), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_moderation_events_agent_id", "moderation_events", ["agent_id"], unique=False)
    op.create_index("ix_moderation_events_created_at", "moderation_events", ["created_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_moderation_events_created_at", table_name="moderation_events")
    op.drop_index("ix_moderation_events_agent_id", table_name="moderation_events")
    op.drop_table("moderation_events")
    op.drop_table("webhook_circuit_breakers")
    op.drop_column("processed_events", "stage_rerank_ms")
    op.drop_column("processed_events", "stage_retrieval_ms")
    op.drop_column("processed_events", "stage_sql_ms")
    op.drop_column("processed_events", "duplicate_count")
