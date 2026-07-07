from __future__ import annotations

from models.support_diagnosis_models import InvestigationCase, LogSearchPlan, TimeWindow


class LogSearchPlanner:
    """Build a bounded log query plan from extracted diagnosis clues."""

    TIMEOUT_TERMS = ("超时", "timeout", "timed out", "Read timed out", "SocketTimeoutException")
    EXTERNAL_SERVICE_TERMS = {
        "顺丰": ("顺丰", "shunfeng", "SFExpress", "SF"),
    }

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
        api_names = self._api_names(case)
        business_terms = self._business_terms(case)
        if service and keywords:
            mode = "service_api_keyword" if api_names else "service_keyword"
            return LogSearchPlan(
                mode=mode,
                time_window=time_window,
                service=service,
                api_names=api_names,
                business_terms=business_terms,
                keywords=keywords,
                fields=fields,
                search_fields=fields,
                limit=50,
                reason="service candidate and api/error keywords are available" if api_names else "service candidate and error keywords are available",
            )
        if business_terms and keywords:
            return LogSearchPlan(
                mode="business_keyword",
                time_window=time_window,
                business_terms=business_terms,
                keywords=keywords,
                fields=fields,
                search_fields=fields,
                limit=50,
                reason="business anchor and error keywords are available",
            )
        return LogSearchPlan(
            mode="keyword_time",
            time_window=time_window,
            api_names=api_names,
            business_terms=business_terms,
            keywords=keywords,
            fields=fields,
            search_fields=fields,
            limit=50,
            reason="using bounded time window and error keywords",
        )

    def attempts(self, case: InvestigationCase, primary: LogSearchPlan | None = None) -> list[LogSearchPlan]:
        primary = primary or self.plan(case)
        if primary.trace_id or primary.request_id:
            return [primary.model_copy(update={"keywords": self._attempt_keywords(primary)})]

        attempts: list[LogSearchPlan] = []
        seen: set[tuple[str, str | None, tuple[str, ...], str]] = set()

        def add(mode: str, service: str | None, keywords: list[str], reason: str, time_window: TimeWindow | None = None) -> None:
            cleaned = list(dict.fromkeys([value for value in keywords if value]))[:8]
            if not cleaned:
                return
            current_time = time_window or primary.time_window
            key = (mode, service, tuple(cleaned), current_time.raw)
            if key in seen:
                return
            seen.add(key)
            attempts.append(primary.model_copy(update={
                "mode": mode,
                "service": service,
                "keywords": cleaned,
                "time_window": current_time,
                "reason": reason,
            }))

        base_keywords = self._attempt_keywords(primary)
        service_variants = self._service_variants(primary.service)
        add(primary.mode, primary.service, base_keywords, primary.reason)
        for service in service_variants[1:]:
            add("service_variant_keyword", service, base_keywords, "retry with service alias")

        api_names = primary.api_names or self._api_names(case)
        timeout_terms = self._timeout_terms(case, primary)
        external_terms = self._external_terms(case)

        for service in service_variants:
            for timeout_term in timeout_terms:
                add("service_api_keyword", service, [*api_names, timeout_term], "retry service/API with timeout synonym")
            if external_terms:
                add("service_api_keyword", service, [*api_names, external_terms[0]], "retry service/API with external service term")

        if api_names:
            for timeout_term in timeout_terms:
                add("api_keyword", None, [*api_names, timeout_term], "retry API name without service filter")
            add("api_keyword", None, api_names, "retry API name only without service filter")

        if external_terms:
            for timeout_term in timeout_terms:
                add("external_service_keyword", None, [external_terms[0], timeout_term], "retry external service with timeout synonym")
            add("external_service_keyword", None, external_terms[:3], "retry external service aliases only")

        if len(attempts) == 1 and base_keywords:
            add("expanded_keyword_time", None, base_keywords, "retry keywords without service filter")
        return attempts[:30]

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
            values.extend(item.value for item in case.clues.api_names)
        values.extend(value for value in (case.entities.get("error_type"), case.entities.get("field")) if value)
        parts: list[str] = []
        for value in values:
            parts.extend(part.strip() for part in str(value).split(",") if part.strip())
        return list(dict.fromkeys(parts))[:8]

    def _attempt_keywords(self, plan: LogSearchPlan) -> list[str]:
        return list(dict.fromkeys([*plan.keywords, *plan.api_names, *plan.business_terms]))[:8]

    def _service_variants(self, service: str | None) -> list[str | None]:
        if not service:
            return [None]
        variants = [service]
        if service.startswith("applog_"):
            variants.append(service.removeprefix("applog_"))
        else:
            variants.append(f"applog_{service}")
        return list(dict.fromkeys(variants))

    def _timeout_terms(self, case: InvestigationCase, plan: LogSearchPlan) -> list[str]:
        values = [*plan.keywords, str(case.entities.get("error_type") or "")]
        joined = ",".join(values).lower()
        if "超时" in joined or "timeout" in joined:
            return list(self.TIMEOUT_TERMS)
        return []

    def _external_terms(self, case: InvestigationCase) -> list[str]:
        values: list[str] = []
        canonical = str(case.entities.get("external_service") or "")
        if case.clues:
            values.extend(item.value for item in case.clues.external_services)
        if canonical:
            values.append(canonical)
        terms: list[str] = []
        for value in values:
            terms.extend(self.EXTERNAL_SERVICE_TERMS.get(value, (value,)))
        return list(dict.fromkeys(terms))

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

    def _api_names(self, case: InvestigationCase) -> list[str]:
        values: list[str] = []
        if case.clues:
            values.extend(item.value for item in case.clues.api_names)
        if case.entities.get("api_name"):
            values.append(str(case.entities["api_name"]))
        return list(dict.fromkeys(values))[:8]

    def _business_terms(self, case: InvestigationCase) -> list[str]:
        values: list[str] = []
        for key in ("patient_id", "order_id", "visit_id", "work_order_id", "task_id", "register_no"):
            value = case.entities.get(key)
            if value:
                values.append(str(value))
        if case.clues:
            for key in ("patient_id", "order_id", "visit_id", "work_order_id"):
                clue = getattr(case.clues, key, None)
                if clue:
                    values.append(clue.value)
        return list(dict.fromkeys(values))[:8]
