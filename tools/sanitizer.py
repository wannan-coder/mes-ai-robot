from __future__ import annotations

import re
from typing import Any

SENSITIVE_PATTERNS = [
    re.compile(r"(?i)(cookie|token|authorization|sessionid|secret|password)\s*[:=]\s*[^\s,;]+"),
    re.compile(r"\b1[3-9]\d{9}\b"),
    re.compile(r"\b\d{17}[0-9Xx]\b"),
    re.compile(r"\b[A-Za-z0-9_=-]{32,}\b"),
]
SENSITIVE_KEYS = {"cookie", "token", "authorization", "sessionid", "secret", "password", "api_key", "apikey"}


def sanitize_text(value: Any) -> str:
    text = str(value or "")
    for pattern in SENSITIVE_PATTERNS:
        text = pattern.sub(lambda match: _mask(match.group(0)), text)
    return text


def sanitize_dict(value: dict[str, Any]) -> dict[str, Any]:
    sanitized: dict[str, Any] = {}
    for key, val in value.items():
        key_text = str(key)
        if key_text.lower() in SENSITIVE_KEYS:
            sanitized[key] = "***"
        elif isinstance(val, str):
            sanitized[key] = sanitize_text(val)
        elif isinstance(val, dict):
            sanitized[key] = sanitize_dict(val)
        elif isinstance(val, list):
            sanitized[key] = [sanitize_dict(item) if isinstance(item, dict) else sanitize_text(item) if isinstance(item, str) else item for item in val]
        else:
            sanitized[key] = val
    return sanitized


def _mask(value: str) -> str:
    if ":" in value or "=" in value:
        key = re.split(r"[:=]", value, maxsplit=1)[0]
        return f"{key}=***"
    return "***"
