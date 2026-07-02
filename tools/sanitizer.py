from __future__ import annotations

import re
from typing import Any

SENSITIVE_PATTERNS = [
    re.compile(r"(?i)(cookie|token|authorization|sessionid|secret)\s*[:=]\s*[^\s,;]+"),
    re.compile(r"\b1[3-9]\d{9}\b"),
    re.compile(r"\b\d{17}[0-9Xx]\b"),
    re.compile(r"\b[A-Za-z0-9_=-]{32,}\b"),
]


def sanitize_text(value: Any) -> str:
    text = str(value or "")
    for pattern in SENSITIVE_PATTERNS:
        text = pattern.sub(lambda match: _mask(match.group(0)), text)
    return text


def sanitize_dict(value: dict[str, Any]) -> dict[str, Any]:
    return {key: sanitize_text(val) if isinstance(val, str) else val for key, val in value.items()}


def _mask(value: str) -> str:
    if ":" in value or "=" in value:
        key = re.split(r"[:=]", value, maxsplit=1)[0]
        return f"{key}=***"
    return "***"
