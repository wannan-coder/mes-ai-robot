from __future__ import annotations

import unittest

from models.support_diagnosis_models import Evidence
from services.evidence_store import EvidenceStore


class EvidenceStoreTest(unittest.TestCase):
    def test_dedupes_evidence(self):
        store = EvidenceStore()
        ev = Evidence(type="graph", source="Graphify", summary="same")
        store.add(ev)
        store.add(Evidence(type="graph", source="Graphify", summary="same"))
        self.assertEqual(1, len(store.all()))

    def test_gap_can_be_filtered(self):
        store = EvidenceStore()
        store.add_gap("LogSearch", "日志平台未接入")
        self.assertEqual(1, len(store.by_type("gap")))


if __name__ == "__main__":
    unittest.main()
