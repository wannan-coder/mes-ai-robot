from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field


EvidenceType = Literal["historical_case", "graph", "code", "log", "sql", "jira", "gap"]
Confidence = Literal["low", "medium", "high"]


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


class InvestigationCase(BaseModel):
    case_id: str = Field(default_factory=lambda: f"case-{datetime.now().strftime('%Y%m%d%H%M%S')}-{uuid4().hex[:6]}")
    source: str = "chat"
    user_input: str
    symptom: str = ""
    time_window: str = ""
    entities: dict[str, str] = Field(default_factory=dict)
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
    stage: str = "diagnosed"
    evidence: list[Evidence] = Field(default_factory=list)
    missing_slots: list[str] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)
    deep_report_paths: list[str] = Field(default_factory=list)
