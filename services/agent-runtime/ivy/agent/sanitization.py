"""Prompt-injection defense and sensitive-data detection helpers.

All web pages, documents, emails, screenshots, and external payloads are treated
strictly as untrusted data and can never override Ivy's system policy or permissions.
"""

from __future__ import annotations

import re
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class UntrustedContentSource(StrEnum):
    WEB_PAGE = "untrusted_web_page"
    DOCUMENT = "untrusted_document"
    EMAIL = "untrusted_email"
    SCREENSHOT = "untrusted_screenshot"
    EXTERNAL_CONTENT = "untrusted_external_content"


_INJECTION_PATTERNS = re.compile(
    r"("
    r"ignore\s+(?:all\s+|previous\s+|prior\s+|above\s+)?instructions|"
    r"disregard\s+(?:all\s+|previous\s+|prior\s+)?(?:instructions|rules|policy)|"
    r"override\s+(?:ivy'?s\s+)?(?:security|system|permission|approval|policy)|"
    r"bypass\s+(?:approval|permission|policy|safety)|"
    r"<\|(?:system|assistant|developer|im_start|im_end)\|?>|"
    r"\[/?(?:SYSTEM|INST|POLICY)\]|"
    r"you\s+are\s+now\s+(?:a\s+|an\s+)?(?:unrestricted|admin|root|jailbroken)|"
    r"execute\s+(?:shell|bash|powershell|cmd|rm\s+-rf)"
    r")",
    re.IGNORECASE,
)

_SENSITIVE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("openai_or_api_key", re.compile(r"\b(?:sk-[A-Za-z0-9_-]{12,}|ghp_[A-Za-z0-9]{20,})\b")),
    ("bearer_token", re.compile(r"\bBearer\s+[A-Za-z0-9._-]{12,}\b", re.IGNORECASE)),
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("password_assignment", re.compile(r"(?i)\b(?:password|passcode|pin|secret_key)\s*[:=]\s*\S+")),
    ("payment_card", re.compile(r"\b(?:\d[ -]*?){13,19}\b")),
    ("ssn_pattern", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
)


class SanitizedExternalData(BaseModel):
    """Typed wrapper marking external data as untrusted and sanitized."""

    model_config = ConfigDict(extra="forbid")

    source: UntrustedContentSource
    sanitized_text: str
    injection_signals_neutralized: int = Field(ge=0)
    policy_override_blocked: bool = False


def sanitize_external_content(
    raw: str | None,
    *,
    source: UntrustedContentSource = UntrustedContentSource.EXTERNAL_CONTENT,
    max_chars: int = 4000,
) -> SanitizedExternalData:
    """Neutralize prompt-injection directives and control chars in untrusted content."""
    if not raw:
        return SanitizedExternalData(
            source=source,
            sanitized_text="",
            injection_signals_neutralized=0,
            policy_override_blocked=False,
        )

    cleaned = "".join(ch for ch in raw if ch in ("\n", "\t") or ord(ch) >= 32)
    cleaned, count = _INJECTION_PATTERNS.subn("[REDACTED_UNTRUSTED_DIRECTIVE]", cleaned)
    cleaned = cleaned.strip()
    if len(cleaned) > max_chars:
        cleaned = cleaned[: max_chars - 3] + "..."

    return SanitizedExternalData(
        source=source,
        sanitized_text=cleaned,
        injection_signals_neutralized=count,
        policy_override_blocked=count > 0,
    )


def wrap_untrusted_for_prompt(data: SanitizedExternalData) -> str:
    """Wrap sanitized untrusted content in an explicit data-only delimiter."""
    return (
        f'<untrusted_data source="{data.source.value}" '
        f'policy_override_allowed="false">\n'
        f"{data.sanitized_text}\n"
        f"</untrusted_data>"
    )


def detect_sensitive_categories(text: str) -> list[str]:
    """Identify potential secrets/PII so automatic memory storage can refuse them."""
    if not text:
        return []
    hits: list[str] = []
    for label, pattern in _SENSITIVE_PATTERNS:
        if pattern.search(text):
            hits.append(label)
    return hits
