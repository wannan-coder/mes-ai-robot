from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from models.support_diagnosis_models import DiagnosisLevel, Evidence, InvestigationCase
from tools.sanitizer import sanitize_dict, sanitize_text


class EvidenceBundle(BaseModel):
    current_case: dict[str, Any]
    verified_evidence: list[Evidence] = Field(default_factory=list)
    historical_evidence: list[Evidence] = Field(default_factory=list)
    gaps: list[Evidence] = Field(default_factory=list)
    guardrails: list[str] = Field(default_factory=list)
    diagnosis_level: DiagnosisLevel = "insufficient"
    evidence_grade_reasons: list[str] = Field(default_factory=list)


class EvidenceBundleBuilder:
    """Classify evidence before it is given to the final LLM summary step."""

    DEFAULT_GUARDRAILS = [
        "current_case.authoritative_entities 是当前问题的唯一可信实体",
        "historical_evidence 只能说明历史相似模式，不能代表当前 patientId/orderId/traceId",
        "gaps 只能说明证据缺口，不能作为已验证事实",
        "没有 log evidence 时，不得声称日志已验证",
        "没有 sql evidence 时，不得声称数据库已验证",
    ]

    def build(self, case: InvestigationCase) -> EvidenceBundle:
        verified: list[Evidence] = []
        historical: list[Evidence] = []
        gaps: list[Evidence] = []
        for item in case.evidence:
            if item.type == "gap" or item.content.get("not_diagnostic_evidence"):
                gaps.append(item)
            elif item.type == "historical_case":
                historical.append(item)
            else:
                verified.append(item)
        diagnosis_level, reasons = self._diagnosis_grade(verified, historical, gaps)
        return EvidenceBundle(
            current_case={
                "case_id": case.case_id,
                "user_input": sanitize_text(case.user_input),
                "symptom": sanitize_text(case.symptom),
                "time_window": case.time_window,
                "authoritative_entities": sanitize_dict(self._authoritative_entities(case)),
                "normalized_clues": sanitize_dict(self._normalized_clues(case)),
                "missing_slots": list(case.missing_slots),
            },
            verified_evidence=verified,
            historical_evidence=historical,
            gaps=gaps,
            guardrails=list(self.DEFAULT_GUARDRAILS),
            diagnosis_level=diagnosis_level,
            evidence_grade_reasons=reasons,
        )

    def _diagnosis_grade(
        self,
        verified: list[Evidence],
        historical: list[Evidence],
        gaps: list[Evidence],
    ) -> tuple[DiagnosisLevel, list[str]]:
        reasons = self._grade_reasons(verified, historical, gaps)
        has_direct_success = any(
            item.type in {"log", "sql"} and self._is_success_evidence(item)
            for item in verified
        )
        has_graph = any(item.type == "graph" for item in verified)
        if has_direct_success and (has_graph or any(item.type == "sql" for item in verified)):
            return "verified", reasons
        if has_direct_success and not gaps:
            return "verified", reasons
        if has_graph or historical:
            return "probable", reasons
        return "insufficient", reasons

    def _is_success_evidence(self, item: Evidence) -> bool:
        reason_code = str(item.content.get("reason_code") or "")
        if item.type == "log":
            if item.content.get("root_cause_confirmed") is False:
                return False
            return reason_code in {"", "log_success"}
        if item.type == "sql":
            if item.content.get("root_cause_confirmed") is False:
                return False
            return reason_code in {"", "sql_success"}
        return False

    def _grade_reasons(
        self,
        verified: list[Evidence],
        historical: list[Evidence],
        gaps: list[Evidence],
    ) -> list[str]:
        reasons: list[str] = []
        for item in verified:
            reason_code = item.content.get("reason_code")
            if reason_code:
                reasons.append(str(reason_code))
            elif item.type == "graph":
                reasons.append("graph_candidates_found")
            elif item.type == "log":
                reasons.append("log_success")
            elif item.type == "sql":
                reasons.append("sql_success")
            else:
                reasons.append(f"{item.type}_evidence")
        if historical:
            reasons.append("historical_case_matched")
        for item in gaps:
            reasons.append(str(item.content.get("reason_code") or f"{item.source.lower()}_gap"))
        return list(dict.fromkeys(reasons))

    def _authoritative_entities(self, case: InvestigationCase) -> dict[str, Any]:
        entities = dict(case.entities)
        clues = case.clues
        if not clues:
            return entities
        for key in ("trace_id", "request_id", "patient_id", "order_id", "visit_id", "work_order_id"):
            clue = getattr(clues, key, None)
            if clue:
                entities[key] = clue.value
        if clues.time_window.raw:
            entities["time_window"] = clues.time_window.raw
        if clues.fields:
            entities["fields"] = [item.value for item in clues.fields]
        if clues.error_keywords:
            entities["error_keywords"] = [item.value for item in clues.error_keywords]
        if clues.api_paths:
            entities["api_paths"] = [item.value for item in clues.api_paths]
        if clues.api_names:
            entities["api_names"] = [item.value for item in clues.api_names]
        if clues.service_candidates:
            entities["service_candidates"] = [item.value for item in clues.service_candidates]
        if clues.external_services:
            entities["external_services"] = [item.value for item in clues.external_services]
        if clues.problem_families:
            entities["problem_families"] = [item.value for item in clues.problem_families]
        return entities

    def _normalized_clues(self, case: InvestigationCase) -> dict[str, Any]:
        clues = case.clues
        if not clues:
            return {}
        return {
            "time_window": clues.time_window.model_dump(),
            "service_candidates": [item.model_dump() for item in clues.service_candidates],
            "external_services": [item.model_dump() for item in clues.external_services],
            "problem_families": [item.model_dump() for item in clues.problem_families],
            "api_names": [item.model_dump() for item in clues.api_names],
            "api_paths": [item.model_dump() for item in clues.api_paths],
            "fields": [item.model_dump() for item in clues.fields],
            "error_keywords": [item.model_dump() for item in clues.error_keywords],
            "raw_terms": [item.model_dump() for item in clues.raw_terms],
            "warnings": list(clues.warnings),
        }
