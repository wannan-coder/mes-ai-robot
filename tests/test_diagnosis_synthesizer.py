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

    def test_historical_and_graph_without_direct_evidence_is_medium(self):
        case = InvestigationCase(user_input="x", evidence=[
            Evidence(type="historical_case", source="DEN", summary="root"),
            Evidence(type="graph", source="Graphify", summary="located"),
        ])
        response = DiagnosisSynthesizer().synthesize(case)
        self.assertEqual("medium", response.confidence)

    def test_direct_evidence_with_graph_is_high(self):
        case = InvestigationCase(user_input="x", evidence=[
            Evidence(type="sql", source="Houyi", summary="verified"),
            Evidence(type="graph", source="Graphify", summary="located"),
        ])
        response = DiagnosisSynthesizer().synthesize(case)
        self.assertEqual("high", response.confidence)

    def test_gap_becomes_next_action(self):
        case = InvestigationCase(user_input="x", evidence=[Evidence(type="gap", source="Houyi", summary="disabled")])
        response = DiagnosisSynthesizer().synthesize(case)
        self.assertIn("Houyi", " ".join(response.next_actions))

    def test_log_no_hits_asks_for_better_anchor_not_enablement(self):
        case = InvestigationCase(
            user_input="x",
            evidence=[Evidence(type="gap", source="LogSearch", summary="no hits", content={"reason_code": "log_no_hits"})],
        )
        response = DiagnosisSynthesizer().synthesize(case)

        joined = " ".join(response.next_actions)
        self.assertIn("重新检索日志", joined)
        self.assertNotIn("允许日志检索", joined)

    def test_houyi_auth_failed_asks_for_login(self):
        case = InvestigationCase(
            user_input="x",
            evidence=[Evidence(type="gap", source="Houyi", summary="failed", content={"reason_code": "sql_auth_failed"})],
        )
        response = DiagnosisSynthesizer().synthesize(case)

        self.assertIn("重新登录 Houyi CLI", " ".join(response.next_actions))


if __name__ == "__main__":
    unittest.main()
