import pytest
from pydantic import ValidationError

from app.schemas.subscription import SubscriptionCreateRequest


def test_subscription_topic_is_trimmed() -> None:
    request = SubscriptionCreateRequest(topic="  food delivery offers  ")

    assert request.topic == "food delivery offers"


@pytest.mark.parametrize("topic", ["", "   "])
def test_subscription_topic_cannot_be_empty(topic: str) -> None:
    with pytest.raises(ValidationError):
        SubscriptionCreateRequest(topic=topic)
