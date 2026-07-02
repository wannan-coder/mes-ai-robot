from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from models.support_diagnosis_models import Evidence, InvestigationCase
from services.knowledge_store import KnowledgeStore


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
    def __init__(
        self,
        service: HistoricalCaseService | None = None,
        min_score: int = 1,
        knowledge_store: KnowledgeStore | None = None,
    ) -> None:
        self.service = service or HistoricalCaseService()
        self.min_score = min_score
        self.knowledge_store = knowledge_store

    def retrieve(self, case: InvestigationCase, limit: int = 5) -> list[Evidence]:
        knowledge_evidence = self._retrieve_from_knowledge_store(case, limit)
        if knowledge_evidence:
            return knowledge_evidence
        return self._retrieve_from_json(case, limit)

    def _retrieve_from_knowledge_store(self, case: InvestigationCase, limit: int) -> list[Evidence]:
        if not self.knowledge_store:
            return []
        query = " ".join([case.user_input, case.symptom, " ".join(case.entities.values())])
        try:
            documents = self.knowledge_store.search(query, top_k=limit)
        except Exception:
            return []
        evidence: list[Evidence] = []
        for doc in documents:
            evidence.append(Evidence(
                type="historical_case" if doc.source_type == "historical_case" else "jira",
                source=doc.source_key,
                summary=self._document_summary(doc),
                content={
                    "score": doc.score,
                    "source_type": doc.source_type,
                    "source_key": doc.source_key,
                    "content_preview": doc.content[:500],
                    "tags": doc.tags,
                },
                supports=[doc.title],
                confidence=0.75,
            ))
        return evidence

    def _document_summary(self, doc) -> str:
        if doc.source_type == "historical_case":
            for line in doc.content.splitlines():
                if "clinical" in line.lower() or "data too long" in line.lower():
                    return line
        return doc.title

    def _retrieve_from_json(self, case: InvestigationCase, limit: int) -> list[Evidence]:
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
                content={"score": score, "source_type": "historical_case_json", "source_key": item.get("case_key"), "case": item},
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

