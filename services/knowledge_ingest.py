from __future__ import annotations

from pathlib import Path
from typing import Any

from services.historical_case_service import HistoricalCaseService
from services.knowledge_store import KnowledgeStore


class KnowledgeIngestor:
    def __init__(self, knowledge_store: KnowledgeStore | None = None) -> None:
        self.knowledge_store = knowledge_store or KnowledgeStore()

    def ingest_historical_cases(self, cases_dir: str | Path | None = None) -> dict[str, int]:
        service = HistoricalCaseService(cases_dir)
        ingested = 0
        skipped = 0
        for item in service.load_cases():
            try:
                source_key = str(item.get("case_key") or item.get("id") or item.get("title") or f"case-{ingested + 1}")
                title = str(item.get("title") or source_key)
                self.knowledge_store.upsert_document(
                    source_type="historical_case",
                    source_key=source_key,
                    title=title,
                    content=self._case_to_text(item),
                    tags=self._case_tags(item),
                )
                ingested += 1
            except Exception:
                skipped += 1
        return {"ingested": ingested, "skipped": skipped}

    def _case_to_text(self, item: dict[str, Any]) -> str:
        parts: list[str] = []
        for key in (
            "case_key",
            "title",
            "symptom",
            "root_cause",
            "resolution",
            "error_keywords",
            "related_fields",
            "related_tables",
            "related_code",
        ):
            value = item.get(key)
            if isinstance(value, list):
                parts.extend(str(part) for part in value)
            elif value:
                parts.append(str(value))
        return "\n".join(parts)

    def _case_tags(self, item: dict[str, Any]) -> list[str]:
        tags = []
        for key in ("error_keywords", "related_fields", "related_tables"):
            value = item.get(key)
            if isinstance(value, list):
                tags.extend(str(part) for part in value)
        return tags
