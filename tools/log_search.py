from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

import httpx

from models.support_diagnosis_models import Evidence, InvestigationCase
from tools.sanitizer import sanitize_dict, sanitize_text


@dataclass(frozen=True)
class LogHit:
    service: str
    trace_id: str = ""
    timestamp: str = ""
    message: str = ""
    raw: dict[str, Any] = field(default_factory=dict)


class LogSearchTool:
    def __init__(
        self,
        base_url: str | None = None,
        token: str | None = None,
        index: str | None = None,
        timeout_seconds: float = 10,
    ) -> None:
        self.base_url = base_url if base_url is not None else os.getenv("LOG_SEARCH_BASE_URL", "")
        self.token = token if token is not None else os.getenv("LOG_SEARCH_TOKEN", "")
        self.index = index if index is not None else os.getenv("LOG_SEARCH_INDEX", "")
        self.time_field = os.getenv("LOG_SEARCH_TIME_FIELD", "timestamp")
        self.trace_field = os.getenv("LOG_SEARCH_TRACE_FIELD", "traceId")
        self.timeout_seconds = timeout_seconds

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.token and self.index)

    async def search(
        self,
        time_window: str,
        keywords: list[str],
        service: str | None = None,
        trace_id: str | None = None,
        limit: int = 50,
    ) -> list[LogHit]:
        if not self.configured:
            return []
        payload = {
            "index": self.index,
            "time_window": time_window,
            "keywords": keywords,
            "service": service,
            "trace_id": trace_id,
            "limit": min(limit, 100),
        }
        headers = {"Authorization": f"Bearer {self.token}"}
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.post(self.base_url.rstrip("/") + "/search", json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()
        rows = data.get("hits", data if isinstance(data, list) else [])
        hits: list[LogHit] = []
        for row in rows[:limit]:
            if not isinstance(row, dict):
                continue
            hits.append(LogHit(
                service=sanitize_text(row.get("service") or service or ""),
                trace_id=sanitize_text(row.get("trace_id") or row.get(self.trace_field) or trace_id or ""),
                timestamp=sanitize_text(row.get("timestamp") or row.get(self.time_field) or ""),
                message=sanitize_text(row.get("message") or row.get("msg") or "")[:500],
                raw=sanitize_dict({key: value for key, value in row.items() if key not in {"message", "msg"}}),
            ))
        return hits


class LogSearchNode:
    def __init__(self, tool: LogSearchTool | None = None) -> None:
        self.tool = tool or LogSearchTool()

    async def collect(self, case: InvestigationCase, allow_log_search: bool = False) -> list[Evidence]:
        keywords = [value for value in (case.entities.get("error_type"), case.entities.get("field")) if value]
        if not allow_log_search:
            return [Evidence(type="gap", source="LogSearch", summary="Log search disabled", content={"keywords": keywords}, confidence=0.0)]
        try:
            hits = await self.tool.search(case.time_window, keywords, trace_id=case.entities.get("trace_id"))
        except TimeoutError as exc:
            return [Evidence(type="gap", source="LogSearch", summary="Log search timeout", content={"error": str(exc), "keywords": keywords}, confidence=0.0)]
        except Exception as exc:
            return [Evidence(type="gap", source="LogSearch", summary="Log search failed", content={"error": str(exc), "keywords": keywords}, confidence=0.0)]
        if not hits:
            return [Evidence(type="gap", source="LogSearch", summary="Log platform not connected or no hits", content={"keywords": keywords}, confidence=0.0)]
        return [Evidence(
            type="log",
            source="LogSearch",
            summary=f"Found {len(hits)} log hits",
            content={"hits": [hit.__dict__ for hit in hits[:20]]},
            confidence=0.8,
        )]
