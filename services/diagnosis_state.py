from __future__ import annotations

from typing import Any, TypedDict

from models.support_diagnosis_models import DiagnosisResponse, Evidence, InvestigationCase, SupportDiagnosisRequest


class DiagnosisState(TypedDict, total=False):
    request: SupportDiagnosisRequest
    case: InvestigationCase | None
    memory_context: dict[str, Any]
    memory_evidence: list[Evidence]
    knowledge_evidence: list[Evidence]
    graph_evidence: list[Evidence]
    log_evidence: list[Evidence]
    sql_evidence: list[Evidence]
    gaps: list[Evidence]
    loop_history: list[dict[str, Any]]
    final_response: DiagnosisResponse | None
