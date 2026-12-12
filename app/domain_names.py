import re


_DOMAIN_PATTERN = re.compile(
    r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$"
)


def normalize_domain(value: str) -> str:
    normalized = value.rstrip(".").casefold()
    if not _DOMAIN_PATTERN.fullmatch(normalized):
        raise ValueError("Domain must be a valid DNS hostname")
    return normalized
