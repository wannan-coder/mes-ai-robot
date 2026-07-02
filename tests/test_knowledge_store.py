from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from services.knowledge_store import KnowledgeStore


class KnowledgeStoreTest(unittest.TestCase):
    def test_search_returns_bm25_ranked_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = KnowledgeStore(Path(tmp) / "knowledge.db")
            store.upsert_document("historical_case", "DEN-1", "clinical_situation overflow", "Data too long for clinical_situation", ["clinical_situation"])
            store.upsert_document("historical_case", "DEN-2", "unrelated", "order status mismatch", ["status"])

            results = store.search("clinical_situation Data too long", top_k=5)

            self.assertGreaterEqual(len(results), 1)
            self.assertEqual("DEN-1", results[0].source_key)

    def test_upsert_updates_existing_document(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = KnowledgeStore(Path(tmp) / "knowledge.db")
            first_id = store.upsert_document("jira", "MES-1", "old", "old content", [])
            second_id = store.upsert_document("jira", "MES-1", "new title", "clinical_situation new content", [])

            self.assertEqual(first_id, second_id)
            results = store.search("clinical_situation", top_k=5)
            self.assertEqual("new title", results[0].title)


if __name__ == "__main__":
    unittest.main()
