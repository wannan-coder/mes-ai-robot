from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx


@dataclass(frozen=True)
class LogHit:
    service: str
    trace_id: str = ""
    timestamp: str = ""
    message: str = ""
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class LogSearchQuery:
    time_window: str
    keywords: list[str]
    service: str | None = None
    trace_id: str | None = None
    request_id: str | None = None
    limit: int = 50


class LogSearchAdapter(Protocol):
    @property
    def configured(self) -> bool:
        ...

    async def search(self, query: LogSearchQuery) -> list[LogHit]:
        ...


class ConfigurableHttpLogSearchAdapter:
    """HTTP adapter for the internal log search gateway shape."""

    def __init__(
        self,
        base_url: str | None = None,
        token: str | None = None,
        index: str | None = None,
        timeout_seconds: float = 10,
        time_field: str | None = None,
        trace_field: str | None = None,
    ) -> None:
        self.base_url = base_url if base_url is not None else os.getenv("LOG_SEARCH_BASE_URL", "")
        self.token = token if token is not None else os.getenv("LOG_SEARCH_TOKEN", "")
        self.index = index if index is not None else os.getenv("LOG_SEARCH_INDEX", "")
        self.time_field = time_field if time_field is not None else os.getenv("LOG_SEARCH_TIME_FIELD", "timestamp")
        self.trace_field = trace_field if trace_field is not None else os.getenv("LOG_SEARCH_TRACE_FIELD", "traceId")
        self.timeout_seconds = timeout_seconds

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.token and self.index)

    async def search(self, query: LogSearchQuery) -> list[LogHit]:
        if not self.configured:
            return []
        payload = {
            "index": self.index,
            "time_window": query.time_window,
            "keywords": query.keywords,
            "service": query.service,
            "trace_id": query.trace_id,
            "request_id": query.request_id,
            "limit": min(query.limit, 100),
        }
        headers = {"Authorization": f"Bearer {self.token}"}
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.post(self.base_url.rstrip("/") + "/search", json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()
        rows = data.get("hits", data if isinstance(data, list) else [])
        hits: list[LogHit] = []
        for row in rows[:query.limit]:
            if not isinstance(row, dict):
                continue
            hits.append(LogHit(
                service=str(row.get("service") or query.service or ""),
                trace_id=str(row.get("trace_id") or row.get(self.trace_field) or query.trace_id or ""),
                timestamp=str(row.get("timestamp") or row.get(self.time_field) or ""),
                message=str(row.get("message") or row.get("msg") or ""),
                raw={key: value for key, value in row.items() if key not in {"message", "msg"}},
            ))
        return hits


class FakeLogSearchAdapter:
    def __init__(self, hits: list[LogHit] | None = None, configured: bool = True) -> None:
        self.hits = hits or []
        self._configured = configured
        self.queries: list[LogSearchQuery] = []

    @property
    def configured(self) -> bool:
        return self._configured

    async def search(self, query: LogSearchQuery) -> list[LogHit]:
        self.queries.append(query)
        if not self.configured:
            return []
        return self.hits[: query.limit]
