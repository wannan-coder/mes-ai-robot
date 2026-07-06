from __future__ import annotations

from models.support_diagnosis_models import InvestigationCase, LogSearchPlan, TimeWindow


class LogSearchPlanner:
    """Build a bounded log query plan from extracted diagnosis clues."""

    def plan(self, case: InvestigationCase) -> LogSearchPlan:
        keywords = self._keywords(case)
        fields = self._fields(case)
        service = self._service(case)
        time_window = self._time_window(case)
        trace_id = self._entity(case, "trace_id")
        request_id = self._entity(case, "request_id")
        if trace_id:
            if not time_window.raw:
                time_window = TimeWindow(raw="最近24小时", confidence="medium")
            return LogSearchPlan(
                mode="trace_exact",
                time_window=time_window,
                trace_id=trace_id,
                keywords=keywords,
                fields=fields,
                limit=50,
                reason="high-confidence trace_id is available",
            )
        if request_id:
            if not time_window.raw:
                time_window = TimeWindow(raw="最近24小时", confidence="medium")
            return LogSearchPlan(
                mode="request_exact",
                time_window=time_window,
                request_id=request_id,
                keywords=keywords,
                fields=fields,
                limit=50,
                reason="request_id is available",
            )
        if not time_window.raw:
            time_window = TimeWindow(raw="最近2小时", confidence="low")
        if service and keywords:
            return LogSearchPlan(
                mode="service_keyword",
                time_window=time_window,
                service=service,
                keywords=keywords,
                fields=fields,
                limit=50,
                reason="service candidate and error keywords are available",
            )
        return LogSearchPlan(
            mode="keyword_time",
            time_window=time_window,
            keywords=keywords,
            fields=fields,
            limit=50,
            reason="using bounded time window and error keywords",
        )

    def _time_window(self, case: InvestigationCase) -> TimeWindow:
        if case.clues and case.clues.time_window.raw:
            return case.clues.time_window
        if case.time_window:
            return TimeWindow(raw=case.time_window, confidence="high")
        return TimeWindow(raw="", confidence="low")

    def _entity(self, case: InvestigationCase, key: str) -> str:
        if case.clues:
            clue = getattr(case.clues, key, None)
            if clue and clue.confidence in {"high", "medium"}:
                return clue.value
        return str(case.entities.get(key) or "")

    def _keywords(self, case: InvestigationCase) -> list[str]:
        values: list[str] = []
        if case.clues:
            values.extend(item.value for item in case.clues.error_keywords)
            values.extend(item.value for item in case.clues.fields)
        values.extend(value for value in (case.entities.get("error_type"), case.entities.get("field")) if value)
        parts: list[str] = []
        for value in values:
            parts.extend(part.strip() for part in str(value).split(",") if part.strip())
        return list(dict.fromkeys(parts))[:8]

    def _fields(self, case: InvestigationCase) -> list[str]:
        if case.clues and case.clues.fields:
            return list(dict.fromkeys(item.value for item in case.clues.fields))
        field = case.entities.get("field")
        return [field] if field else []

    def _service(self, case: InvestigationCase) -> str | None:
        if case.clues and case.clues.service_candidates:
            return case.clues.service_candidates[0].value
        value = case.entities.get("service")
        return str(value) if value else None
