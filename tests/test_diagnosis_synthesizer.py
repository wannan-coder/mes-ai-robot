from __future__ import annotations

import unittest

from models.support_diagnosis_models import Evidence, InvestigationCase
from services.diagnosis_synthesizer import DiagnosisSynthesizer


class DiagnosisSynthesizerTest(unittest.TestCase):
    def test_historical_case_alone_is_medium(self):
        case = InvestigationCase(user_input="x", evidence=[Evidence(type="historical_case", source="DEN", summary="root")])
        response = DiagnosisSynthesizer().synthesize(case)
        self.assertEqual("medium", response.confidence)
        self.assertEqual("root", response.summary)

    def test_two_real_evidence_types_are_high(self):
        case = InvestigationCase(user_input="x", evidence=[
            Evidence(type="historical_case", source="DEN", summary="root"),
            Evidence(type="graph", source="Graphify", summary="located"),
        ])
        response = DiagnosisSynthesizer().synthesize(case)
        self.assertEqual("high", response.confidence)

    def test_gap_becomes_next_action(self):
        case = InvestigationCase(user_input="x", evidence=[Evidence(type="gap", source="Houyi", summary="disabled")])
        response = DiagnosisSynthesizer().synthesize(case)
        self.assertIn("Houyi", " ".join(response.next_actions))


if __name__ == "__main__":
    unittest.main()
