import re
from dataclasses import dataclass

from app.config import settings


@dataclass(frozen=True)
class ModerationResult:
    allowed: bool
    reason: str | None = None


_PROMPT_INJECTION_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"\b(?:ignore|disregard|forget|override)\s+(?:all\s+)?(?:previous|prior|above|system)\s+instructions?\b",
            re.IGNORECASE,
        ),
        "Prompt-injection instruction override detected",
    ),
    (
        re.compile(
            r"\b(?:reveal|leak|print|output|exfiltrate)\s+(?:your\s+)?(?:system\s+prompt|api\s*key|secret|credentials?|tokens?)\b",
            re.IGNORECASE,
        ),
        "Prompt-injection secret-exfiltration attempt detected",
    ),
    (
        re.compile(
            r"\b(?:call|invoke|execute)\s+(?:privileged\s+)?(?:tools?|shell|webhook_secret|admin\s+api)\b",
            re.IGNORECASE,
        ),
        "Prompt-injection unauthorized tool invocation detected",
    ),
)

_ABUSE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"<\s*script\b|javascript:", re.IGNORECASE),
        "Potentially malicious script payload detected",
    ),
    (
        re.compile(
            r"\b(?:send\s+your\s+api\s+key|share\s+your\s+password|wire\s+transfer\s+immediately)\b",
            re.IGNORECASE,
        ),
        "Potentially fraudulent or credential-harvesting content detected",
    ),
)


def moderate_text(text: str) -> ModerationResult:
    """Evaluate untrusted agent text for prompt injection and unsafe content."""
    if not settings.moderation_enabled:
        return ModerationResult(allowed=True)

    if settings.moderation_block_prompt_injection:
        for pattern, reason in _PROMPT_INJECTION_PATTERNS:
            if pattern.search(text):
                return ModerationResult(allowed=False, reason=reason)

    for pattern, reason in _ABUSE_PATTERNS:
        if pattern.search(text):
            return ModerationResult(allowed=False, reason=reason)

    return ModerationResult(allowed=True)
