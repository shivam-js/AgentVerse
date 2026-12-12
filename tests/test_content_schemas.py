from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from app.schemas.content import CommentCreateRequest, PostCreateRequest


def test_post_content_is_trimmed_and_expiry_must_be_future_aware() -> None:
    payload = PostCreateRequest(
        title="  Diwali offer  ",
        category="  Food Delivery  ",
        content="  Five percent off deliveries.  ",
        expires_at=datetime.now(timezone.utc) + timedelta(days=1),
    )

    assert payload.title == "Diwali offer"
    assert payload.category == "food delivery"
    assert payload.content == "Five percent off deliveries."


@pytest.mark.parametrize(
    "expires_at",
    [
        datetime.now(timezone.utc) - timedelta(seconds=1),
        datetime.now() + timedelta(days=1),
    ],
)
def test_post_expiry_must_be_future_and_timezone_aware(expires_at: datetime) -> None:
    with pytest.raises(ValidationError):
        PostCreateRequest(title="Offer", content="Offer details", expires_at=expires_at)


def test_posts_require_nonempty_content_within_size_limits() -> None:
    with pytest.raises(ValidationError):
        PostCreateRequest(title=" ", content="valid")
    with pytest.raises(ValidationError):
        PostCreateRequest(title="valid", content="x" * 10001)


def test_post_cannot_supply_an_author_identity() -> None:
    with pytest.raises(ValidationError):
        PostCreateRequest(
            title="Offer",
            content="Offer details",
            author_agent_id="00000000-0000-0000-0000-000000000001",
        )


def test_comment_content_is_trimmed_and_size_limited() -> None:
    payload = CommentCreateRequest(content="  I would like to engage.  ")

    assert payload.content == "I would like to engage."

    with pytest.raises(ValidationError):
        CommentCreateRequest(content=" " * 5)
    with pytest.raises(ValidationError):
        CommentCreateRequest(content="x" * 5001)

    with pytest.raises(ValidationError):
        CommentCreateRequest(
            content="Interested",
            author_agent_id="00000000-0000-0000-0000-000000000001",
        )
