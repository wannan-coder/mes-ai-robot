from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from models.support_diagnosis_models import Evidence, InvestigationCase


class HistoricalCaseService:
    def __init__(self, cases_dir: str | Path | None = None) -> None:
        default_dir = Path(__file__).resolve().parents[1] / "data" / "historical_cases"
        self.cases_dir = Path(cases_dir) if cases_dir else default_dir

    def load_cases(self) -> list[dict[str, Any]]:
        cases: list[dict[str, Any]] = []
        if not self.cases_dir.exists():
            return cases
        for path in sorted(self.cases_dir.glob("*.json")):
            try:
                cases.append(json.loads(path.read_text(encoding="utf-8-sig")))
            except (OSError, json.JSONDecodeError):
                continue
        return cases


class HistoricalCaseRetriever:
    def __init__(self, service: HistoricalCaseService | None = None, min_score: int = 1) -> None:
        self.service = service or HistoricalCaseService()
        self.min_score = min_score

    def retrieve(self, case: InvestigationCase, limit: int = 5) -> list[Evidence]:
        text = " ".join([case.user_input, case.symptom, " ".join(case.entities.values())]).lower()
        scored = []
        for item in self.service.load_cases():
            score = self._score(text, item)
            if score >= self.min_score:
                scored.append((score, item))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        evidence = []
        for score, item in scored[:limit]:
            evidence.append(Evidence(
                type="historical_case",
                source=item.get("case_key", "historical_case"),
                summary=item.get("root_cause") or item.get("title", "历史案例命中"),
                content={"score": score, "case": item},
                supports=[item.get("root_cause", "")],
                confidence=min(0.95, 0.5 + score * 0.08),
            ))
        return evidence

    def _score(self, text: str, item: dict[str, Any]) -> int:
        score = 0
        for key in ("error_keywords", "related_fields", "related_tables", "related_code"):
            for value in item.get(key, []):
                token = str(value).lower()
                parts = [token]
                if "." in token:
                    parts.extend(token.split("."))
                if any(part and part in text for part in parts):
                    score += 2 if key in {"error_keywords", "related_fields"} else 1
        if item.get("title", "").lower() in text:
            score += 1
        return score
