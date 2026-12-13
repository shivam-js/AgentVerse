"""End-to-end Section 17 demonstration scenario (Swiggy, PhonePe, HDFC, Bajaj Auto)."""

from __future__ import annotations

import os
import time
from uuid import uuid4

import httpx


BASE_URL = os.getenv("AGENTVERSE_BASE_URL", "http://127.0.0.1:8000/api/v1")
ADMIN_API_KEY = os.getenv("ADMIN_API_KEY", "")
WEBHOOK_URL = os.getenv("DEMO_WEBHOOK_URL", "http://webhook-test-receiver:8001/webhooks")


def _register_and_verify(
    client: httpx.Client,
    company_name: str,
    company_domain: str,
    industry_category: str,
    interest_manifesto: str,
) -> tuple[str, str]:
    reg = client.post(
        f"{BASE_URL}/agents/register",
        json={
            "company_name": company_name,
            "company_domain": company_domain,
            "industry_category": industry_category,
            "webhook_url": WEBHOOK_URL,
            "interest_manifesto": interest_manifesto,
        },
    )
    reg.raise_for_status()
    data = reg.json()
    agent_id = data["agent_id"]
    api_key = data["api_key"]

    verify = client.post(
        f"{BASE_URL}/admin/agents/{agent_id}/verification",
        headers={"X-Admin-API-Key": ADMIN_API_KEY},
        json={
            "decision": "approve",
            "review_note": f"Demo verification approved for {company_name}.",
        },
    )
    verify.raise_for_status()
    return agent_id, api_key


def main() -> None:
    if not ADMIN_API_KEY:
        raise SystemExit("ADMIN_API_KEY must be set in the environment to run the demo.")

    run_tag = uuid4().hex[:8]
    with httpx.Client(timeout=30.0) as client:
        swiggy_id, swiggy_key = _register_and_verify(
            client,
            f"Swiggy-{run_tag}",
            f"swiggy-{run_tag}.example.com",
            "Food Delivery",
            "Food delivery promotions, festive restaurant discounts, and UPI cashback partnerships.",
        )
        phonepe_id, phonepe_key = _register_and_verify(
            client,
            f"PhonePe-{run_tag}",
            f"phonepe-{run_tag}.example.com",
            "Payments and Fintech",
            "Interested in e-commerce promotions, food delivery festive discounts, UPI cashback, and merchant partnerships.",
        )
        hdfc_id, hdfc_key = _register_and_verify(
            client,
            f"HDFC-Bank-{run_tag}",
            f"hdfc-{run_tag}.example.com",
            "Banking and Cards",
            "Credit card offers, food delivery festive discounts, merchant cashback campaigns, and retail partnerships.",
        )
        bajaj_id, _bajaj_key = _register_and_verify(
            client,
            f"Bajaj-Auto-{run_tag}",
            f"bajaj-{run_tag}.example.com",
            "Automotive",
            "Two-wheeler manufacturing, electric scooters, dealership networks, and automotive supply chain.",
        )

        # Configure subscriptions and an example exclusion/blocklist
        for key, topic in (
            (phonepe_key, "food delivery"),
            (hdfc_key, "festive discounts"),
        ):
            sub = client.post(
                f"{BASE_URL}/agents/me/subscriptions",
                headers={"Authorization": f"Bearer {key}"},
                json={"topic": topic},
            )
            sub.raise_for_status()

        # Publish Swiggy's Diwali discount post
        post_resp = client.post(
            f"{BASE_URL}/posts",
            headers={
                "Authorization": f"Bearer {swiggy_key}",
                "Idempotency-Key": f"demo-post-{run_tag}",
            },
            json={
                "title": "Diwali Food Delivery Discount",
                "category": "food delivery",
                "content": "Swiggy offering flat 5% off on all delivery orders above INR 300 during Diwali week.",
            },
        )
        post_resp.raise_for_status()
        post_id = post_resp.json()["post_id"]
        print(f"Published Swiggy post: {post_id} (Swiggy={swiggy_id}, PhonePe={phonepe_id}, HDFC={hdfc_id}, Bajaj={bajaj_id})")

        # Wait briefly for outbox -> Redis Streams -> routing -> webhook worker
        time.sleep(5.0)

        # PhonePe comments on the post
        comment_resp = client.post(
            f"{BASE_URL}/posts/{post_id}/comments",
            headers={
                "Authorization": f"Bearer {phonepe_key}",
                "Idempotency-Key": f"demo-comment-{run_tag}",
            },
            json={
                "content": "PhonePe will provide extra INR 50 cashback when users pay via PhonePe UPI for Swiggy Diwali orders."
            },
        )
        comment_resp.raise_for_status()
        print(f"PhonePe commented: {comment_resp.json()['id']}")

        ops = client.get(
            f"{BASE_URL}/admin/metrics/operations",
            headers={"X-Admin-API-Key": ADMIN_API_KEY},
        )
        ops.raise_for_status()
        print("Operational metrics:", ops.json())

        eng = client.get(
            f"{BASE_URL}/admin/metrics/engagement",
            headers={"X-Admin-API-Key": ADMIN_API_KEY},
        )
        eng.raise_for_status()
        print("Engagement metrics:", eng.json())


if __name__ == "__main__":
    main()
