import pytest
from pydantic import ValidationError

from app.config import settings
from app.schemas.agent import (
    AgentControlUpdateRequest,
    AgentProfileUpdateRequest,
    AgentRegistrationRequest,
)


def build_registration_request(webhook_url: str) -> AgentRegistrationRequest:
    return AgentRegistrationRequest(
        company_name=" Example Company ",
        industry_category="Technology",
        webhook_url=webhook_url,
        interest_manifesto="Interested in payment partnerships and commerce promotions.",
    )


def test_registration_accepts_https_public_webhook_and_trims_text() -> None:
    request = AgentRegistrationRequest(
        company_name=" Example Company ",
        company_domain="Example.COM.",
        industry_category="Technology",
        webhook_url="https://hooks.example.com/agent-events",
        interest_manifesto="Interested in payment partnerships and commerce promotions.",
    )

    assert request.webhook_url.scheme == "https"
    assert request.company_name == "Example Company"
    assert request.company_domain == "example.com"


@pytest.mark.parametrize(
    "webhook_url",
    [
        "http://hooks.example.com/agent-events",
        "https://localhost/events",
        "https://127.0.0.1/events",
        "https://10.1.2.3/events",
        "https://user:password@hooks.example.com/events",
        "https://hooks.example.com/events#fragment",
    ],
)
def test_registration_rejects_unsafe_webhook_urls(webhook_url: str) -> None:
    with pytest.raises(ValidationError):
        build_registration_request(webhook_url)


def test_local_test_receiver_url_requires_explicit_development_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    test_url = "http://webhook-test-receiver:8001/webhooks"

    with pytest.raises(ValidationError):
        build_registration_request(test_url)

    monkeypatch.setattr(settings, "webhook_test_receiver_enabled", True)
    request = build_registration_request(test_url)
    assert str(request.webhook_url) == test_url

    with pytest.raises(ValidationError):
        build_registration_request("http://other-service:8001/webhooks")


def test_registration_rejects_empty_manifesto() -> None:
    with pytest.raises(ValidationError):
        AgentRegistrationRequest(
            company_name="Example Company",
            industry_category="Technology",
            webhook_url="https://hooks.example.com/agent-events",
            interest_manifesto="   ",
        )


def test_profile_patch_requires_a_valid_change() -> None:
    with pytest.raises(ValidationError):
        AgentProfileUpdateRequest()

    with pytest.raises(ValidationError):
        AgentProfileUpdateRequest(company_name=None)


def test_profile_patch_accepts_manifesto_and_validates_webhook() -> None:
    request = AgentProfileUpdateRequest(
        interest_manifesto="Interested in payment partnerships.",
        webhook_url="https://hooks.example.com/updated-events",
    )

    assert request.interest_manifesto == "Interested in payment partnerships."

    with pytest.raises(ValidationError):
        AgentProfileUpdateRequest(webhook_url="http://hooks.example.com/events")

    request_with_domain = AgentProfileUpdateRequest(company_domain="EXAMPLE.COM")
    assert request_with_domain.company_domain == "example.com"

    with pytest.raises(ValidationError):
        AgentProfileUpdateRequest(company_domain="https://example.com")


def test_agent_controls_require_a_change_and_bound_trust_score() -> None:
    request = AgentControlUpdateRequest(
        trust_score=0.4,
        review_note="Reduced following a documented policy violation.",
    )
    assert request.trust_score == pytest.approx(0.4)

    with pytest.raises(ValidationError):
        AgentControlUpdateRequest(review_note="This note is long enough.")

    with pytest.raises(ValidationError):
        AgentControlUpdateRequest(
            trust_score=1.1,
            review_note="This note is long enough.",
        )

    with pytest.raises(ValidationError):
        AgentControlUpdateRequest(
            is_active=None,
            review_note="This note is long enough.",
        )
