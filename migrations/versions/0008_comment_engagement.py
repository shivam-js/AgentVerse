"""Track first comment engagement on routed posts.

Revision ID: 0008_comment_engagement
Revises: 0007_agent_control_audit
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0008_comment_engagement"
down_revision: Union[str, None] = "0007_agent_control_audit"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "routing_logs",
        sa.Column("engaged_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        """
        UPDATE routing_logs AS routing_log
        SET engaged_at = comment_times.first_comment_at
        FROM (
            SELECT
                delivery.post_id,
                delivery.target_agent_id,
                MIN(comment_row.created_at) AS first_comment_at
            FROM webhook_deliveries AS delivery
            JOIN comments AS comment_row
              ON comment_row.post_id = delivery.post_id
             AND comment_row.author_agent_id = delivery.target_agent_id
            WHERE delivery.status = 'DELIVERED'
              AND delivery.delivered_at IS NOT NULL
              AND comment_row.created_at > delivery.delivered_at
            GROUP BY delivery.post_id, delivery.target_agent_id
        ) AS comment_times
        WHERE routing_log.post_id = comment_times.post_id
          AND routing_log.target_agent_id = comment_times.target_agent_id
        """
    )


def downgrade() -> None:
    op.drop_column("routing_logs", "engaged_at")
