from __future__ import annotations

from models.support_diagnosis_models import Evidence, InvestigationCase
from tools.log_search_adapter import ConfigurableHttpLogSearchAdapter, LogHit, LogSearchAdapter, LogSearchQuery
from tools.sanitizer import sanitize_dict, sanitize_text


class LogSearchTool:
    def __init__(
        self,
        base_url: str | None = None,
        token: str | None = None,
        index: str | None = None,
        timeout_seconds: float = 10,
        adapter: LogSearchAdapter | None = None,
    ) -> None:
        self.adapter = adapter or ConfigurableHttpLogSearchAdapter(
            base_url=base_url,
            token=token,
            index=index,
            timeout_seconds=timeout_seconds,
        )
        self.base_url = getattr(self.adapter, "base_url", "")
        self.token = getattr(self.adapter, "token", "")
        self.index = getattr(self.adapter, "index", "")

    @property
    def configured(self) -> bool:
        return bool(getattr(self.adapter, "configured", False))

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
        query = LogSearchQuery(
            time_window=time_window,
            keywords=keywords,
            service=service,
            trace_id=trace_id,
            limit=limit,
        )
        hits = await self.adapter.search(query)
        return [self._sanitize_hit(hit, service=service, trace_id=trace_id) for hit in hits[:limit]]

    def _sanitize_hit(self, hit: LogHit, service: str | None = None, trace_id: str | None = None) -> LogHit:
        return LogHit(
            service=sanitize_text(hit.service or service or ""),
            trace_id=sanitize_text(hit.trace_id or trace_id or ""),
            timestamp=sanitize_text(hit.timestamp or ""),
            message=sanitize_text(hit.message or "")[:500],
            raw=sanitize_dict(hit.raw),
        )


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