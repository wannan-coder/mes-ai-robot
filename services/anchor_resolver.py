from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from models.support_diagnosis_models import Evidence, InvestigationCase
from tools.sanitizer import sanitize_text


AnchorStrength = Literal["strong", "medium", "weak"]
AnchorSource = Literal["user", "log", "sql", "case"]


@dataclass(frozen=True)
class AnchorCandidate:
    name: str
    value: str
    strength: AnchorStrength
    source: AnchorSource
    confidence: str = "medium"
    reason: str = ""


class AnchorResolver:
    STRONG_KEYS = ("patient_id", "order_id", "visit_id")
    MEDIUM_KEYS = ("register_no",)
    WEAK_KEYS = ("patient_name", "phone_suffix", "organization_name", "doctor_name")
    LOG_PATTERNS = {
        "patient_id": re.compile(r"\b(?:patientId|patient_id|patients_id)\s*[:=：]\s*([A-Za-z0-9_.-]+)", re.IGNORECASE),
        "order_id": re.compile(r"\b(?:orderId|order_id|订单ID|订单号)\s*[:=：]\s*([A-Za-z0-9_.-]+)", re.IGNORECASE),
        "visit_id": re.compile(r"\b(?:visitId|visit_id|就诊ID)\s*[:=：]\s*([A-Za-z0-9_.-]+)", re.IGNORECASE),
        "request_id": re.compile(r"\b(?:requestId|request_id)\s*[:=：]\s*([A-Za-z0-9_.-]+)", re.IGNORECASE),
    }

    def resolve_from_case(self, case: InvestigationCase) -> list[AnchorCandidate]:
        anchors: list[AnchorCandidate] = []
        for key in self.STRONG_KEYS:
            value = self._case_value(case, key)
            if value:
                anchors.append(AnchorCandidate(key, value, "strong", "user", "high", f"{key} supplied by user"))
        for key in self.MEDIUM_KEYS:
            value = self._case_value(case, key)
            if value:
                anchors.append(AnchorCandidate(key, value, "medium", "user", "medium", f"{key} supplied by user"))
        for key in self.WEAK_KEYS:
            value = self._case_value(case, key)
            if value:
                anchors.append(AnchorCandidate(key, value, "weak", "user", "medium", f"{key} supplied by user"))
        return self._dedupe(anchors)

    def resolve_from_evidence(self, evidence_items: list[Evidence]) -> list[AnchorCandidate]:
        anchors: list[AnchorCandidate] = []
        for item in evidence_items:
            if item.type == "historical_case":
                continue
            if item.type == "sql":
                anchors.extend(self._from_sql_evidence(item))
            elif item.type == "log":
                anchors.extend(self._from_log_evidence(item))
        return self._dedupe(anchors)

    def has_strong_anchor(self, case: InvestigationCase) -> bool:
        return any(anchor.strength == "strong" for anchor in self.resolve_from_case(case))

    def has_weak_anchor(self, case: InvestigationCase) -> bool:
        return any(anchor.strength == "weak" for anchor in self.resolve_from_case(case))

    def _case_value(self, case: InvestigationCase, key: str) -> str:
        value = str(case.entities.get(key) or "")
        if value:
            return value
        clues = case.clues
        clue = getattr(clues, key, None) if clues else None
        return str(getattr(clue, "value", "") or "")

    def _from_sql_evidence(self, item: Evidence) -> list[AnchorCandidate]:
        rows = item.content.get("data") or []
        if not isinstance(rows, list) or len(rows) != 1:
            return []
        row = rows[0]
        if not isinstance(row, dict):
            return []
        anchors: list[AnchorCandidate] = []
        template = item.content.get("template")
        id_anchor = ""
        if template in {"order_status_by_order_id", "orders_by_patient_id", "orders_by_patient_id_recent", "order_by_register_no"}:
            id_anchor = "order_id"
        elif template in {"patients_by_name", "patient_by_name"}:
            id_anchor = "patient_id"
        elif template in {"recent_visits_by_patient_id", "visit_by_patient_id"}:
            id_anchor = "visit_id"
        mapping = {
            "id": id_anchor,
            "order_id": "order_id",
            "patients_id": "patient_id",
            "patient_id": "patient_id",
            "visit_id": "visit_id",
        }
        for source_key, anchor_name in mapping.items():
            if not anchor_name:
                continue
            value = row.get(source_key)
            if value not in (None, ""):
                anchors.append(AnchorCandidate(anchor_name, str(value), "strong", "sql", "high", f"unique SQL row provided {source_key}"))
        return anchors

    def _from_log_evidence(self, item: Evidence) -> list[AnchorCandidate]:
        anchors: list[AnchorCandidate] = []
        hits = item.content.get("hits") or []
        if not isinstance(hits, list):
            return anchors
        for hit in hits[:5]:
            if not isinstance(hit, dict):
                continue
            text = " ".join(str(hit.get(key) or "") for key in ("trace_id", "message", "raw"))
            for name, pattern in self.LOG_PATTERNS.items():
                match = pattern.search(text)
                if match:
                    strength = "strong" if name in self.STRONG_KEYS else "medium"
                    anchors.append(AnchorCandidate(name, sanitize_text(match.group(1)), strength, "log", "medium", "extracted from log hit"))
            trace_id = hit.get("trace_id")
            if trace_id:
                anchors.append(AnchorCandidate("trace_id", sanitize_text(str(trace_id)), "medium", "log", "medium", "log hit trace id"))
        return anchors

    def _dedupe(self, anchors: list[AnchorCandidate]) -> list[AnchorCandidate]:
        result: list[AnchorCandidate] = []
        seen: set[tuple[str, str]] = set()
        for anchor in anchors:
            if not anchor.value:
                continue
            key = (anchor.name, anchor.value)
            if key in seen:
                continue
            seen.add(key)
            result.append(anchor)
        return result
