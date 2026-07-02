from __future__ import annotations

from models.support_diagnosis_models import Evidence


class EvidenceStore:
    def __init__(self) -> None:
        self._evidence: list[Evidence] = []
        self._seen: set[tuple[str, str, str]] = set()

    def add(self, evidence: Evidence) -> Evidence:
        key = (evidence.type, evidence.source, evidence.summary)
        if key not in self._seen:
            self._seen.add(key)
            self._evidence.append(evidence)
        return evidence

    def add_gap(self, source: str, summary: str, content: dict | None = None) -> Evidence:
        return self.add(Evidence(type="gap", source=source, summary=summary, content=content or {}, confidence=0.0))

    def extend(self, evidence_items: list[Evidence]) -> list[Evidence]:
        for evidence in evidence_items:
            self.add(evidence)
        return self.all()

    def by_type(self, evidence_type: str) -> list[Evidence]:
        return [item for item in self._evidence if item.type == evidence_type]

    def all(self) -> list[Evidence]:
        return list(self._evidence)
