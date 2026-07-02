from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from models.support_diagnosis_models import Evidence, InvestigationCase


@dataclass(frozen=True)
class LogHit:
    service: str
    trace_id: str = ""
    timestamp: str = ""
    message: str = ""
    raw: dict[str, Any] = field(default_factory=dict)


class LogSearchTool:
    async def search(
        self,
        time_window: str,
        keywords: list[str],
        service: str | None = None,
        trace_id: str | None = None,
        limit: int = 50,
    ) -> list[LogHit]:
        return []


class LogSearchNode:
    def __init__(self, tool: LogSearchTool | None = None) -> None:
        self.tool = tool or LogSearchTool()

    async def collect(self, case: InvestigationCase, allow_log_search: bool = False) -> list[Evidence]:
        keywords = [value for value in (case.entities.get("error_type"), case.entities.get("field")) if value]
        if not allow_log_search:
            return [Evidence(type="gap", source="LogSearch", summary="Log search disabled", content={"keywords": keywords}, confidence=0.0)]
        hits = await self.tool.search(case.time_window, keywords, trace_id=case.entities.get("trace_id"))
        if not hits:
            return [Evidence(type="gap", source="LogSearch", summary="Log platform not connected or no hits", content={"keywords": keywords}, confidence=0.0)]
        return [Evidence(type="log", source="LogSearch", summary=f"Found {len(hits)} log hits", content={"hits": [hit.__dict__ for hit in hits[:20]]}, confidence=0.8)]
