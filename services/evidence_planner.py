from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from models.support_diagnosis_models import Evidence, InvestigationCase
from services.anchor_resolver import AnchorResolver


InvestigationTool = Literal["houyi_anchor", "houyi_observe", "log_search", "graphify", "stop"]


@dataclass(frozen=True)
class InvestigationAction:
    tool: InvestigationTool
    reason: str
    required_inputs: dict[str, str] = field(default_factory=dict)
    confidence: str = "medium"


class EvidencePlanner:
    def __init__(self, anchor_resolver: AnchorResolver | None = None) -> None:
        self.anchor_resolver = anchor_resolver or AnchorResolver()

    def plan_next(
        self,
        case: InvestigationCase,
        evidence_items: list[Evidence],
        history: list[InvestigationAction] | None = None,
    ) -> InvestigationAction:
        history = history or []
        if self._has_blocking_candidate(evidence_items):
            return InvestigationAction("stop", "multiple business candidates require user confirmation", confidence="high")
        if self._has_direct_sql_validation(evidence_items):
            return InvestigationAction("stop", "direct SQL validation evidence is available", confidence="high")

        if self.anchor_resolver.has_strong_anchor(case) and not self._done(history, "houyi_observe"):
            return InvestigationAction("houyi_observe", "strong business anchor is available", self._anchor_inputs(case), "high")

        if self.anchor_resolver.has_weak_anchor(case) and not self._done(history, "houyi_anchor"):
            return InvestigationAction("houyi_anchor", "natural-language business anchor needs controlled Houyi resolution", self._anchor_inputs(case), "medium")

        if self._has_direct_validation(evidence_items):
            return InvestigationAction("stop", "direct diagnostic evidence is available", confidence="high")

        if self._should_search_logs(case, evidence_items, history):
            return InvestigationAction("log_search", "new business or API clues can improve log search", self._log_inputs(case), "medium")

        if self._should_search_graph(case, history):
            return InvestigationAction("graphify", "API/service/error clues can improve code graph search", self._graph_inputs(case), "medium")

        return InvestigationAction("stop", "no new evidence action is useful", confidence="medium")

    def _done(self, history: list[InvestigationAction], tool: str) -> bool:
        return any(item.tool == tool for item in history)

    def _has_blocking_candidate(self, evidence_items: list[Evidence]) -> bool:
        for item in evidence_items:
            rows = item.content.get("data") or []
            if item.content.get("diagnostic_scope") == "candidate_resolution" and isinstance(rows, list) and len(rows) != 1:
                return True
        return False

    def _has_direct_validation(self, evidence_items: list[Evidence]) -> bool:
        return any(item.type in {"log", "sql"} and item.content.get("root_cause_confirmed") is True for item in evidence_items)

    def _has_direct_sql_validation(self, evidence_items: list[Evidence]) -> bool:
        return any(item.type == "sql" and item.content.get("root_cause_confirmed") is True for item in evidence_items)

    def _should_search_logs(self, case: InvestigationCase, evidence_items: list[Evidence], history: list[InvestigationAction]) -> bool:
        if self._done(history, "log_search"):
            return False
        has_any_log_attempt = any(item.source == "LogSearch" for item in evidence_items)
        has_log = any(item.source == "LogSearch" and item.type != "gap" for item in evidence_items)
        has_new_business = any(case.entities.get(key) for key in ("patient_id", "order_id", "visit_id", "register_no"))
        has_api = bool(case.entities.get("service") or case.entities.get("api_name") or case.entities.get("error_type"))
        if has_any_log_attempt and not has_new_business:
            return False
        return (has_new_business or has_api) and not has_log

    def _should_search_graph(self, case: InvestigationCase, history: list[InvestigationAction]) -> bool:
        if self._done(history, "graphify"):
            return False
        return bool(case.entities.get("api_name") or case.entities.get("service") or case.entities.get("field"))

    def _anchor_inputs(self, case: InvestigationCase) -> dict[str, str]:
        return {key: str(value) for key, value in case.entities.items() if key in {"patient_id", "order_id", "visit_id", "patient_name", "phone_suffix", "register_no"}}

    def _log_inputs(self, case: InvestigationCase) -> dict[str, str]:
        return {key: str(value) for key, value in case.entities.items() if key in {"time_window", "trace_id", "request_id", "patient_id", "order_id", "visit_id", "service", "api_name", "error_type"}}

    def _graph_inputs(self, case: InvestigationCase) -> dict[str, str]:
        return {key: str(value) for key, value in case.entities.items() if key in {"service", "api_name", "field", "error_type", "external_service"}}
