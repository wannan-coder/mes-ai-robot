from __future__ import annotations

import unittest

from models.support_diagnosis_models import ClueValue, Evidence, ExtractedClues, InvestigationCase, TimeWindow
from services.evidence_bundle import EvidenceBundleBuilder


class EvidenceBundleTest(unittest.TestCase):
    def test_classifies_verified_historical_and_gap_evidence(self):
        case = InvestigationCase(
            user_input="今天上午 patientId:4 报错",
            entities={"patient_id": "4"},
            clues=ExtractedClues(
                time_window=TimeWindow(raw="今天上午", confidence="high"),
                patient_id=ClueValue(value="4"),
            ),
            evidence=[
                Evidence(type="sql", source="Houyi", summary="verified"),
                Evidence(type="graph", source="Graphify", summary="located"),
                Evidence(type="historical_case", source="DiagnosisMemory", summary="similar", content={"historical_only": True}),
                Evidence(type="gap", source="LogSearch", summary="no hits", content={"reason_code": "log_no_hits"}),
            ],
        )

        bundle = EvidenceBundleBuilder().build(case)

        self.assertEqual(2, len(bundle.verified_evidence))
        self.assertEqual(1, len(bundle.historical_evidence))
        self.assertEqual(1, len(bundle.gaps))
        self.assertEqual("4", bundle.current_case["authoritative_entities"]["patient_id"])
        self.assertIn("current_case.authoritative_entities", bundle.guardrails[0])


if __name__ == "__main__":
    unittest.main()
