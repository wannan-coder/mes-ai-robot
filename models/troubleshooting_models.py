from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class TroubleshootingClues:
    """Minimum user clues needed before an online investigation can start."""

    time_window: str = ""
    business_ids: dict[str, str] = field(default_factory=dict)
    symptom: str = ""
    api_paths: list[str] = field(default_factory=list)
    trace_ids: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)

    def completeness_count(self) -> int:
        count = 0
        if self.time_window:
            count += 1
        if self.business_ids or self.api_paths or self.trace_ids:
            count += 1
        if self.symptom:
            count += 1
        return count


@dataclass(frozen=True)
class CodeSearchHit:
    path: str
    line: int
    preview: str


@dataclass(frozen=True)
class TroubleshootingReport:
    time_window: str
    business_ids: dict[str, str]
    symptom: str
    service_scope: list[str]
    code_entries: list[CodeSearchHit]
    conclusion: str
    evidence_gaps: list[str]
    next_steps: list[str]

