import pytest
from pydantic import ValidationError

from app.schemas.exclusion import ExclusionCreateRequest


@pytest.mark.parametrize(
    ("exclusion_type", "value", "normalized"),
    [
        ("domain", "Example.COM.", "example.com"),
        ("industry", " Financial Services ", "financial services"),
        ("category", "Food Delivery", "food delivery"),
    ],
)
def test_exclusion_values_are_normalized(
    exclusion_type: str,
    value: str,
    normalized: str,
) -> None:
    exclusion = ExclusionCreateRequest(exclusion_type=exclusion_type, value=value)

    assert exclusion.value == normalized


def test_domain_exclusion_rejects_urls_and_non_hostnames() -> None:
    with pytest.raises(ValidationError):
        ExclusionCreateRequest(exclusion_type="domain", value="https://example.com")

    with pytest.raises(ValidationError):
        ExclusionCreateRequest(exclusion_type="domain", value="localhost")


def test_exclusion_type_is_limited_to_supported_rules() -> None:
    with pytest.raises(ValidationError):
        ExclusionCreateRequest(exclusion_type="keyword", value="urgent")
