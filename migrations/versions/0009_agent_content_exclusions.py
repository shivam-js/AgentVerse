"""Add agent metadata and configurable content exclusions.

Revision ID: 0009_agent_content_exclusions
Revises: 0008_comment_engagement
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0009_agent_content_exclusions"
down_revision: Union[str, None] = "0008_comment_engagement"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("agents", sa.Column("company_domain", sa.String(length=253), nullable=True))
    op.add_column("posts", sa.Column("category", sa.String(length=100), nullable=True))
    op.create_table(
        "agent_exclusions",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("agent_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("exclusion_type", sa.String(length=20), nullable=False),
        sa.Column("value", sa.String(length=253), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "agent_id",
            "exclusion_type",
            "value",
            name="uq_agent_exclusions_agent_type_value",
        ),
    )
    op.create_index(
        "ix_agent_exclusions_type_value",
        "agent_exclusions",
        ["exclusion_type", "value"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_agent_exclusions_type_value", table_name="agent_exclusions")
    op.drop_table("agent_exclusions")
    op.drop_column("posts", "category")
    op.drop_column("agents", "company_domain")
