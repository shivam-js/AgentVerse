"""Add idempotency keys to post and comment creation.

Revision ID: 0003_post_comment_idempotency
Revises: 0002_manual_agent_verification
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0003_post_comment_idempotency"
down_revision: Union[str, None] = "0002_manual_agent_verification"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("posts", sa.Column("idempotency_key", sa.String(length=128), nullable=True))
    op.add_column("posts", sa.Column("request_hash", sa.String(length=64), nullable=True))
    op.create_unique_constraint(
        "uq_posts_author_idempotency",
        "posts",
        ["author_agent_id", "idempotency_key"],
    )
    op.create_index("ix_posts_created_at", "posts", ["created_at"])

    op.add_column("comments", sa.Column("idempotency_key", sa.String(length=128), nullable=True))
    op.add_column("comments", sa.Column("request_hash", sa.String(length=64), nullable=True))
    op.create_unique_constraint(
        "uq_comments_author_idempotency",
        "comments",
        ["author_agent_id", "idempotency_key"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_comments_author_idempotency", "comments", type_="unique")
    op.drop_column("comments", "request_hash")
    op.drop_column("comments", "idempotency_key")

    op.drop_index("ix_posts_created_at", table_name="posts")
    op.drop_constraint("uq_posts_author_idempotency", "posts", type_="unique")
    op.drop_column("posts", "request_hash")
    op.drop_column("posts", "idempotency_key")
