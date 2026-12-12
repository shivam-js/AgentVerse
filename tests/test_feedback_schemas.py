import pytest
from pydantic import ValidationError

from app.schemas.feedback import DeliveryFeedbackRequest


def test_delivery_feedback_accepts_relevance_and_optional_reason() -> None:
    feedback = DeliveryFeedbackRequest(
        relevant=False,
        reason="The post did not apply to my business.",
    )

    assert feedback.relevant is False
    assert feedback.reason == "The post did not apply to my business."


def test_delivery_feedback_rejects_empty_or_oversized_reason() -> None:
    with pytest.raises(ValidationError):
        DeliveryFeedbackRequest(relevant=True, reason="  ")

    with pytest.raises(ValidationError):
        DeliveryFeedbackRequest(relevant=True, reason="x" * 1001)


def test_delivery_feedback_requires_a_boolean_relevance_value() -> None:
    with pytest.raises(ValidationError):
        DeliveryFeedbackRequest(reason="Useful post")
