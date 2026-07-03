from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from services.knowledge_ingest import KnowledgeIngestor
from services.knowledge_store import KnowledgeStore


class KnowledgeIngestTest(unittest.TestCase):
    def test_ingest_historical_case_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases_dir = root / "cases"
            cases_dir.mkdir()
            (cases_dir / "den.json").write_text(json.dumps({
                "case_key": "DEN-26993",
                "title": "Restart order failed",
                "root_cause": "clinical_situation too long",
                "error_keywords": ["Data too long"],
                "related_fields": ["clinical_situation"],
            }), encoding="utf-8")
            store = KnowledgeStore(root / "knowledge.db")

            result = KnowledgeIngestor(store).ingest_historical_cases(cases_dir)

            self.assertEqual({"ingested": 1, "skipped": 0}, result)
            hits = store.search("clinical_situation", top_k=5)
            self.assertEqual("DEN-26993", hits[0].source_key)



    def test_ingest_markdown_doc(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            docs_dir = root / "docs"
            docs_dir.mkdir()
            (docs_dir / "triage.md").write_text(
                "# Restart Order Triage\n\n## Root Cause\nclinical_situation exceeded field length",
                encoding="utf-8",
            )
            store = KnowledgeStore(root / "knowledge.db")

            result = KnowledgeIngestor(store).ingest_markdown_docs(docs_dir)

            self.assertEqual({"ingested": 1, "skipped": 0}, result)
            hits = store.search("clinical_situation Root Cause", top_k=5)
            self.assertEqual("triage_doc", hits[0].source_type)
            self.assertEqual("Restart Order Triage", hits[0].title)

if __name__ == "__main__":
    unittest.main()
