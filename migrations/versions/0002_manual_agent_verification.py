"""Add auditable manual agent verification.

Revision ID: 0002_manual_agent_verification
Revises: 0001_initial_schema
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0002_manual_agent_verification"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "agents",
        sa.Column(
            "verification_status",
            sa.String(length=30),
            server_default=sa.text("'pending_verification'"),
            nullable=False,
        ),
    )
    op.add_column("agents", sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True))
    op.execute(
        "UPDATE agents SET verification_status = 'verified' WHERE is_verified IS TRUE"
    )
    op.drop_column("agents", "is_verified")

    op.create_table(
        "agent_verification_events",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("review_note", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_agent_verification_events_agent_id",
        "agent_verification_events",
        ["agent_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_agent_verification_events_agent_id", table_name="agent_verification_events")
    op.drop_table("agent_verification_events")
    op.add_column(
        "agents",
        sa.Column("is_verified", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.execute("UPDATE agents SET is_verified = TRUE WHERE verification_status = 'verified'")
    op.drop_column("agents", "verified_at")
    op.drop_column("agents", "verification_status")
