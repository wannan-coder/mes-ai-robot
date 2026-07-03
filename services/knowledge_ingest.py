from __future__ import annotations

import json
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


    def ingest_markdown_docs(self, docs_dir: str | Path, source_type: str = "triage_doc") -> dict[str, int]:
        ingested = 0
        skipped = 0
        for path in sorted(Path(docs_dir).glob("**/*")):
            if not path.is_file() or path.suffix.lower() not in {".md", ".markdown"}:
                continue
            try:
                self.ingest_file(path, source_type=source_type)
                ingested += 1
            except Exception:
                skipped += 1
        return {"ingested": ingested, "skipped": skipped}

    def ingest_file(self, path: str | Path, source_type: str | None = None) -> int:
        file_path = Path(path)
        suffix = file_path.suffix.lower()
        if suffix in {".md", ".markdown"}:
            content = file_path.read_text(encoding="utf-8")
            title = self._markdown_title(content, file_path)
            tags = self._markdown_tags(content)
            return self.knowledge_store.upsert_document(
                source_type=source_type or "triage_doc",
                source_key=str(file_path),
                title=title,
                content=content,
                tags=tags,
            )
        if suffix == ".json":
            item = json.loads(file_path.read_text(encoding="utf-8-sig"))
            source_key = str(item.get("case_key") or item.get("id") or item.get("title") or file_path.stem)
            return self.knowledge_store.upsert_document(
                source_type=source_type or "historical_case",
                source_key=source_key,
                title=str(item.get("title") or source_key),
                content=self._case_to_text(item),
                tags=self._case_tags(item),
            )
        raise ValueError(f"Unsupported knowledge file: {file_path}")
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

    def _markdown_title(self, content: str, file_path: Path) -> str:
        for line in content.splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                return stripped.lstrip("#").strip() or file_path.stem
        return file_path.stem

    def _markdown_tags(self, content: str) -> list[str]:
        tags = []
        for line in content.splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                tag = stripped.lstrip("#").strip()
                if tag:
                    tags.append(tag)
        return list(dict.fromkeys(tags))[:20]