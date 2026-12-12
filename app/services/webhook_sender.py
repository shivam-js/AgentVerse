import hashlib
import hmac
import ipaddress
import json
import socket
import time
from typing import Any

import aiohttp
from aiohttp.abc import AbstractResolver
from aiohttp.resolver import DefaultResolver
from pydantic import AnyHttpUrl, TypeAdapter, ValidationError

from app.config import settings
from app.webhook_urls import WEBHOOK_TEST_RECEIVER_HOST, validate_safe_https_webhook


class UnsafeWebhookDestination(ValueError):
    pass


def _validate_signing_secret(secret: str) -> None:
    if secret == "replace-with-a-long-random-secret" or len(secret.encode("utf-8")) < 32:
        raise RuntimeError("WEBHOOK_SECRET must be a unique random value of at least 32 bytes")


class PublicAddressResolver(AbstractResolver):
    def __init__(self, resolver: AbstractResolver | None = None) -> None:
        self._resolver = resolver or DefaultResolver()

    async def resolve(
        self,
        host: str,
        port: int = 0,
        family: int = socket.AF_INET,
    ) -> list[dict[str, Any]]:
        records = await self._resolver.resolve(host, port, family)
        if not records:
            raise OSError("Webhook host did not resolve")

        for record in records:
            try:
                address = ipaddress.ip_address(record["host"])
            except (KeyError, TypeError, ValueError) as error:
                raise UnsafeWebhookDestination(
                    "Webhook hostname resolved to an invalid IP address"
                ) from error
            is_local_test_receiver = (
                settings.webhook_test_receiver_enabled
                and host.lower() == WEBHOOK_TEST_RECEIVER_HOST
            )
            if is_local_test_receiver:
                if (
                    address.version != 4
                    or not address.is_private
                    or address.is_loopback
                    or address.is_link_local
                    or address.is_reserved
                    or address.is_unspecified
                ):
                    raise UnsafeWebhookDestination(
                        "Test receiver resolved outside the private Docker network"
                    )
            elif not address.is_global:
                raise UnsafeWebhookDestination(
                    "Webhook hostname resolved to a non-public IP address"
                )

        return records

    async def close(self) -> None:
        await self._resolver.close()


def create_http_session() -> aiohttp.ClientSession:
    _validate_signing_secret(settings.webhook_secret)
    timeout = settings.webhook_delivery_timeout_seconds
    connector = aiohttp.TCPConnector(
        resolver=PublicAddressResolver(),
        use_dns_cache=False,
    )
    return aiohttp.ClientSession(
        connector=connector,
        timeout=aiohttp.ClientTimeout(total=timeout, connect=min(timeout, 5.0)),
        trust_env=False,
    )


def _validated_webhook_url(raw_url: str) -> str:
    try:
        parsed_url = TypeAdapter(AnyHttpUrl).validate_python(raw_url)
        return str(validate_safe_https_webhook(parsed_url))
    except (ValidationError, ValueError) as error:
        raise UnsafeWebhookDestination("Webhook URL is invalid or unsafe") from error


def signature_headers(
    delivery_id: str,
    body: bytes,
    secret: str,
    timestamp: str | None = None,
) -> dict[str, str]:
    _validate_signing_secret(secret)
    signed_at = timestamp or str(int(time.time()))
    signed_payload = signed_at.encode("ascii") + b"." + body
    digest = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    return {
        "Content-Type": "application/json",
        "Idempotency-Key": delivery_id,
        "X-AgentVerse-Event": "post.published",
        "X-AgentVerse-Timestamp": signed_at,
        "X-AgentVerse-Signature": f"sha256={digest}",
    }


async def send_webhook(
    client: aiohttp.ClientSession,
    webhook_url: str,
    delivery_id: str,
    payload: dict[str, Any],
) -> int:
    url = _validated_webhook_url(webhook_url)
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    headers = signature_headers(
        delivery_id,
        body,
        settings.webhook_secret,
    )
    async with client.post(
        url,
        data=body,
        headers=headers,
        allow_redirects=False,
    ) as response:
        response_status = response.status
        response.close()
        return response_status
