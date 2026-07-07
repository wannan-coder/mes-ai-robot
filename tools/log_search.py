from __future__ import annotations

from models.support_diagnosis_models import Evidence, InvestigationCase
from services.log_search_plan import LogSearchPlanner
from tools.elasticsearch_cli_adapter import create_elasticsearch_cli_adapter_from_env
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
        self.adapter = adapter or create_elasticsearch_cli_adapter_from_env() or ConfigurableHttpLogSearchAdapter(
            base_url=base_url,
            token=token,
            index=index,
            timeout_seconds=timeout_seconds,
        )
        self.base_url = getattr(self.adapter, "base_url", "")
        self.token = getattr(self.adapter, "token", "")
        self.index = getattr(self.adapter, "index", getattr(getattr(self.adapter, "profile", None), "index", ""))

    @property
    def configured(self) -> bool:
        return bool(getattr(self.adapter, "configured", False))

    async def search(
        self,
        time_window: str,
        keywords: list[str],
        service: str | None = None,
        trace_id: str | None = None,
        request_id: str | None = None,
        limit: int = 50,
    ) -> list[LogHit]:
        if not self.configured:
            return []
        query = LogSearchQuery(
            time_window=time_window,
            keywords=keywords,
            service=service,
            trace_id=trace_id,
            request_id=request_id,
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
    DIAGNOSTIC_LOG_TERMS = (
        "timeout",
        "timed out",
        "read timed out",
        "sockettimeoutexception",
        "data too long",
        "超时",
        "exception",
        "error",
        "失败",
        "异常",
    )

    def __init__(self, tool: LogSearchTool | None = None, planner: LogSearchPlanner | None = None) -> None:
        self.tool = tool or LogSearchTool()
        self.planner = planner or LogSearchPlanner()

    async def collect(self, case: InvestigationCase, allow_log_search: bool = False) -> list[Evidence]:
        plan = self.planner.plan(case)
        attempts = self.planner.attempts(case, plan)
        keywords = list(dict.fromkeys([value for attempt in attempts for value in attempt.keywords]))
        if not allow_log_search:
            return [Evidence(type="gap", source="LogSearch", summary="Log search disabled", content={"reason_code": "log_disabled", "plan": plan.model_dump()}, confidence=0.0)]
        if not self.tool.configured:
            return [Evidence(type="gap", source="LogSearch", summary="Log platform not configured", content={"reason_code": "log_profile_missing", "plan": plan.model_dump()}, confidence=0.0)]
        if not (plan.trace_id or plan.request_id or keywords):
            return [Evidence(type="gap", source="LogSearch", summary="Log query is too broad", content={"reason_code": "log_query_too_broad", "plan": plan.model_dump()}, confidence=0.0)]
        attempt_records = []
        failed_attempts = 0
        last_error = ""
        for attempt in attempts:
            try:
                hits = await self.tool.search(
                    attempt.time_window.raw,
                    attempt.keywords,
                    trace_id=attempt.trace_id,
                    request_id=attempt.request_id,
                    service=attempt.service,
                    limit=attempt.limit,
                )
                attempt_records.append(self._attempt_record(attempt, len(hits)))
            except TimeoutError as exc:
                failed_attempts += 1
                last_error = str(exc)
                attempt_records.append(self._attempt_record(attempt, 0, last_error))
                continue
            except Exception as exc:
                failed_attempts += 1
                last_error = str(exc)
                attempt_records.append(self._attempt_record(attempt, 0, last_error))
                continue
            if hits:
                is_diagnostic = self._has_diagnostic_log_text(hits)
                reason_code = "log_success" if is_diagnostic else "log_context_found"
                return [Evidence(
                    type="log",
                    source="LogSearch",
                    summary=f"Found {len(hits)} diagnostic log hits" if is_diagnostic else f"Found {len(hits)} context log hits",
                    content={
                        "reason_code": reason_code,
                        "diagnostic_scope": "log_error_match" if is_diagnostic else "log_context_observation",
                        "root_cause_confirmed": is_diagnostic,
                        "plan": plan.model_dump(),
                        "attempts": attempt_records,
                        "hits": [hit.__dict__ for hit in hits[:20]],
                    },
                    confidence=0.8,
                )]
        if failed_attempts and failed_attempts == len(attempts):
            return [Evidence(type="gap", source="LogSearch", summary="Log search failed", content={"reason_code": "log_query_failed", "error": last_error, "plan": plan.model_dump(), "attempts": attempt_records}, confidence=0.0)]
        return [Evidence(type="gap", source="LogSearch", summary="Log query returned no hits", content={"reason_code": "log_no_hits", "plan": plan.model_dump(), "attempts": attempt_records}, confidence=0.0)]

    def _attempt_record(self, plan, hit_count: int, error: str = "") -> dict:
        record = {
            "mode": plan.mode,
            "time_window": plan.time_window.model_dump(),
            "service": plan.service,
            "trace_id": plan.trace_id,
            "request_id": plan.request_id,
            "keywords": list(plan.keywords),
            "hit_count": hit_count,
            "reason": plan.reason,
        }
        if error:
            record["error"] = sanitize_text(error)
        return sanitize_dict(record)

    def _has_diagnostic_log_text(self, hits: list[LogHit]) -> bool:
        for hit in hits:
            text = " ".join([hit.message, str(hit.raw)]).lower()
            if any(term.lower() in text for term in self.DIAGNOSTIC_LOG_TERMS):
                return True
        return False
