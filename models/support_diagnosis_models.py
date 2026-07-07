from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field


EvidenceType = Literal["historical_case", "graph", "code", "log", "sql", "jira", "gap"]
Confidence = Literal["low", "medium", "high"]
DiagnosisLevel = Literal["verified", "probable", "insufficient"]
ClueSource = Literal["rule", "llm", "user", "log", "sql", "knowledge"]
ClueConfidence = Literal["low", "medium", "high"]


class SupportDiagnosisOptions(BaseModel):
    allow_sql: bool = False
    allow_log_search: bool = False
    allow_deep_investigation: bool = False


class SupportDiagnosisRequest(BaseModel):
    message: str
    source: str = "chat"
    attachments: list[dict[str, Any]] = Field(default_factory=list)
    options: SupportDiagnosisOptions = Field(default_factory=SupportDiagnosisOptions)


class Evidence(BaseModel):
    evidence_id: str = Field(default_factory=lambda: f"ev-{uuid4().hex[:12]}")
    type: EvidenceType
    source: str
    summary: str
    content: dict[str, Any] = Field(default_factory=dict)
    supports: list[str] = Field(default_factory=list)
    confidence: float = 0.5
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat())


class ReportItem(BaseModel):
    title: str
    detail: str = ""
    source: str = ""
    confidence: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class DiagnosisReport(BaseModel):
    title: str = "技术支持诊断报告"
    conclusion: str = ""
    status: str = ""
    verified_evidence: list[ReportItem] = Field(default_factory=list)
    historical_references: list[ReportItem] = Field(default_factory=list)
    code_candidates: list[ReportItem] = Field(default_factory=list)
    immediate_actions: list[str] = Field(default_factory=list)
    verification_steps: list[str] = Field(default_factory=list)
    long_term_fixes: list[str] = Field(default_factory=list)
    evidence_gaps: list[str] = Field(default_factory=list)
    required_inputs: list[str] = Field(default_factory=list)


class ClueValue(BaseModel):
    value: str
    source: ClueSource = "rule"
    confidence: ClueConfidence = "high"
    reason: str = ""


class TimeWindow(BaseModel):
    raw: str = ""
    normalized_start: str | None = None
    normalized_end: str | None = None
    confidence: ClueConfidence = "low"


class ExtractedClues(BaseModel):
    time_window: TimeWindow = Field(default_factory=TimeWindow)
    trace_id: ClueValue | None = None
    request_id: ClueValue | None = None
    patient_id: ClueValue | None = None
    order_id: ClueValue | None = None
    visit_id: ClueValue | None = None
    work_order_id: ClueValue | None = None
    patient_name: ClueValue | None = None
    phone_suffix: ClueValue | None = None
    register_no: ClueValue | None = None
    organization_name: ClueValue | None = None
    doctor_name: ClueValue | None = None
    service_candidates: list[ClueValue] = Field(default_factory=list)
    external_services: list[ClueValue] = Field(default_factory=list)
    problem_families: list[ClueValue] = Field(default_factory=list)
    api_names: list[ClueValue] = Field(default_factory=list)
    error_keywords: list[ClueValue] = Field(default_factory=list)
    fields: list[ClueValue] = Field(default_factory=list)
    api_paths: list[ClueValue] = Field(default_factory=list)
    raw_terms: list[ClueValue] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class LogSearchPlan(BaseModel):
    mode: Literal[
        "trace_exact",
        "request_exact",
        "keyword_time",
        "service_keyword",
        "service_api_keyword",
        "service_variant_keyword",
        "api_keyword",
        "external_service_keyword",
        "expanded_keyword_time",
        "business_keyword",
        "profile_probe",
    ]
    time_window: TimeWindow = Field(default_factory=TimeWindow)
    index_patterns: list[str] = Field(default_factory=list)
    trace_id: str | None = None
    request_id: str | None = None
    service: str | None = None
    api_names: list[str] = Field(default_factory=list)
    business_terms: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    fields: list[str] = Field(default_factory=list)
    search_fields: list[str] = Field(default_factory=list)
    nested_paths: list[str] = Field(default_factory=list)
    limit: int = 50
    reason: str = ""


class InvestigationCase(BaseModel):
    case_id: str = Field(default_factory=lambda: f"case-{datetime.now().strftime('%Y%m%d%H%M%S')}-{uuid4().hex[:6]}")
    source: str = "chat"
    user_input: str
    symptom: str = ""
    time_window: str = ""
    entities: dict[str, str] = Field(default_factory=dict)
    clues: ExtractedClues | None = None
    similar_cases: list[dict[str, Any]] = Field(default_factory=list)
    graph_candidates: list[dict[str, Any]] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    missing_slots: list[str] = Field(default_factory=list)
    root_cause_candidates: list[dict[str, Any]] = Field(default_factory=list)
    confidence: Confidence = "low"
    stage: str = "created"
    next_action: str = ""


class DiagnosisResponse(BaseModel):
    case_id: str
    summary: str
    confidence: Confidence = "low"
    diagnosis_level: DiagnosisLevel = "insufficient"
    evidence_grade: str = ""
    stage: str = "diagnosed"
    evidence: list[Evidence] = Field(default_factory=list)
    missing_slots: list[str] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)
    deep_report_paths: list[str] = Field(default_factory=list)
    report: DiagnosisReport | None = None


class DiagnosisStreamEvent(BaseModel):
    event: Literal["started", "step", "final", "error"]
    step: str | None = None
    title: str = ""
    status: Literal["pending", "running", "done", "skipped", "failed"] = "done"
    message: str = ""
    data: dict[str, Any] = Field(default_factory=dict)
