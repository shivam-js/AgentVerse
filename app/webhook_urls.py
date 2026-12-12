import ipaddress

from pydantic import AnyHttpUrl

from app.config import settings


WEBHOOK_TEST_RECEIVER_HOST = "webhook-test-receiver"
WEBHOOK_TEST_RECEIVER_PORT = 8001
WEBHOOK_TEST_RECEIVER_PATH = "/webhooks"


def validate_safe_https_webhook(value: AnyHttpUrl) -> AnyHttpUrl:
    if value.username is not None or value.password is not None:
        raise ValueError("webhook_url must not contain credentials")
    if value.fragment:
        raise ValueError("webhook_url must not contain a fragment")

    host = value.host.lower().rstrip(".")
    if value.scheme == "http":
        if (
            settings.webhook_test_receiver_enabled
            and host == WEBHOOK_TEST_RECEIVER_HOST
            and value.port == WEBHOOK_TEST_RECEIVER_PORT
            and value.path == WEBHOOK_TEST_RECEIVER_PATH
            and not value.query
        ):
            return value
        raise ValueError("webhook_url must use HTTPS")
    if value.scheme != "https":
        raise ValueError("webhook_url must use HTTPS")

    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise ValueError("webhook_url must use a public hostname")

    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return value

    if not address.is_global:
        raise ValueError("webhook_url must not point to a private or reserved IP address")

    return value
