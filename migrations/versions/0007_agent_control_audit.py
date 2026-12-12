"""Audit administrative activation and trust-score changes.

Revision ID: 0007_agent_control_audit
Revises: 0006_delivery_feedback
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0007_agent_control_audit"
down_revision: Union[str, None] = "0006_delivery_feedback"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "agent_control_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=30), nullable=False),
        sa.Column("previous_value", sa.String(length=64), nullable=False),
        sa.Column("new_value", sa.String(length=64), nullable=False),
        sa.Column("review_note", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_agent_control_events_agent_id",
        "agent_control_events",
        ["agent_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_agent_control_events_agent_id", table_name="agent_control_events")
    op.drop_table("agent_control_events")
