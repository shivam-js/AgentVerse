"""Store recipient feedback for delivered webhook posts.

Revision ID: 0006_delivery_feedback
Revises: 0005_routing_search_dedup
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0006_delivery_feedback"
down_revision: Union[str, None] = "0005_routing_search_dedup"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "webhook_deliveries",
        sa.Column("feedback_relevant", sa.Boolean(), nullable=True),
    )
    op.add_column(
        "webhook_deliveries",
        sa.Column("feedback_reason", sa.Text(), nullable=True),
    )
    op.add_column(
        "webhook_deliveries",
        sa.Column("feedback_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("webhook_deliveries", "feedback_at")
    op.drop_column("webhook_deliveries", "feedback_reason")
    op.drop_column("webhook_deliveries", "feedback_relevant")
