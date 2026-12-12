import ipaddress

from pydantic import AnyHttpUrl


def validate_safe_https_webhook(value: AnyHttpUrl) -> AnyHttpUrl:
    if value.scheme != "https":
        raise ValueError("webhook_url must use HTTPS")
    if value.username is not None or value.password is not None:
        raise ValueError("webhook_url must not contain credentials")
    if value.fragment:
        raise ValueError("webhook_url must not contain a fragment")

    host = value.host.lower().rstrip(".")
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise ValueError("webhook_url must use a public hostname")

    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return value

    if not address.is_global:
        raise ValueError("webhook_url must not point to a private or reserved IP address")

    return value
