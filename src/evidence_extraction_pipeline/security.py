import re
from typing import Any


PROMPT_INJECTION_PATTERNS = (
    "ignore previous instructions",
    "ignore all previous instructions",
    "system:",
    "developer:",
    "send all data",
    "exfiltrate",
    "reveal system prompt",
)

DOCUMENT_TEXT_KEYS = {"raw_text", "prompt", "model_response", "document_text", "ocr_text"}
EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
PHONE_RE = re.compile(r"(?:\+?1[\s.-]*)?(?:\(?\d{3}\)?[\s.-]*)\d{3}[\s.-]*\d{4}")


def detect_prompt_injection(text: str) -> bool:
    lowered = text.lower()
    return any(pattern in lowered for pattern in PROMPT_INJECTION_PATTERNS)


def redact_for_logging(value: Any, *, key: str | None = None) -> Any:
    if key in DOCUMENT_TEXT_KEYS:
        return "[REDACTED_DOCUMENT_TEXT]"
    if isinstance(value, dict):
        return {
            item_key: redact_for_logging(item_value, key=item_key)
            for item_key, item_value in value.items()
        }
    if isinstance(value, list):
        return [redact_for_logging(item) for item in value]
    if isinstance(value, str):
        return _redact_string(value)
    return value


def _redact_string(value: str) -> str:
    redacted = EMAIL_RE.sub("[REDACTED_EMAIL]", value)
    return PHONE_RE.sub("[REDACTED_PHONE]", redacted)
