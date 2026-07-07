from __future__ import annotations

from models.support_diagnosis_models import ClueValue, Evidence, InvestigationCase
from services.anchor_resolver import AnchorCandidate, AnchorResolver


class CaseEnricher:
    """Merge newly discovered, high-confidence anchors back into the case."""

    def __init__(self, anchor_resolver: AnchorResolver | None = None) -> None:
        self.anchor_resolver = anchor_resolver or AnchorResolver()

    def enrich(self, case: InvestigationCase, evidence_items: list[Evidence]) -> list[AnchorCandidate]:
        anchors = self.anchor_resolver.resolve_from_evidence(evidence_items)
        added: list[AnchorCandidate] = []
        for anchor in anchors:
            if anchor.strength != "strong":
                continue
            if case.entities.get(anchor.name):
                continue
            case.entities[anchor.name] = anchor.value
            self._set_clue(case, anchor)
            added.append(anchor)
        if self._has_multiple_candidates(evidence_items):
            self._add_missing(case, "confirm_business_anchor")
        return added

    def _set_clue(self, case: InvestigationCase, anchor: AnchorCandidate) -> None:
        if case.clues is None:
            return
        if not hasattr(case.clues, anchor.name):
            return
        current = getattr(case.clues, anchor.name)
        if current is not None:
            return
        source = "sql" if anchor.source == "sql" else "log" if anchor.source == "log" else "rule"
        setattr(
            case.clues,
            anchor.name,
            ClueValue(value=anchor.value, source=source, confidence="high", reason=anchor.reason),
        )

    def _has_multiple_candidates(self, evidence_items: list[Evidence]) -> bool:
        for item in evidence_items:
            if item.type != "sql":
                continue
            scope = item.content.get("diagnostic_scope")
            rows = item.content.get("data") or []
            if scope in {"candidate_resolution", "anchor_resolution"} and isinstance(rows, list) and len(rows) > 1:
                return True
        return False

    def _add_missing(self, case: InvestigationCase, slot: str) -> None:
        if slot not in case.missing_slots:
            case.missing_slots.append(slot)
