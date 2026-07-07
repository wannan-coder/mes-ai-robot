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
                service_candidates=[ClueValue(value="ares-api")],
                api_names=[ClueValue(value="generateRegisterNo")],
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
        self.assertEqual(["ares-api"], bundle.current_case["authoritative_entities"]["service_candidates"])
        self.assertEqual("generateRegisterNo", bundle.current_case["normalized_clues"]["api_names"][0]["value"])
        self.assertIn("current_case.authoritative_entities", bundle.guardrails[0])
        self.assertEqual("verified", bundle.diagnosis_level)
        self.assertIn("sql_success", bundle.evidence_grade_reasons)
        self.assertIn("historical_case_matched", bundle.evidence_grade_reasons)
        self.assertIn("log_no_hits", bundle.evidence_grade_reasons)

    def test_historical_only_is_probable(self):
        case = InvestigationCase(
            user_input="x",
            evidence=[Evidence(type="historical_case", source="DEN", summary="similar")],
        )

        bundle = EvidenceBundleBuilder().build(case)

        self.assertEqual("probable", bundle.diagnosis_level)
        self.assertIn("historical_case_matched", bundle.evidence_grade_reasons)

    def test_only_gaps_is_insufficient(self):
        case = InvestigationCase(
            user_input="x",
            evidence=[
                Evidence(type="gap", source="LogSearch", summary="no hits", content={"reason_code": "log_no_hits"}),
                Evidence(type="gap", source="Houyi", summary="auth failed", content={"reason_code": "sql_auth_failed"}),
            ],
        )

        bundle = EvidenceBundleBuilder().build(case)

        self.assertEqual("insufficient", bundle.diagnosis_level)
        self.assertIn("log_no_hits", bundle.evidence_grade_reasons)
        self.assertIn("sql_auth_failed", bundle.evidence_grade_reasons)

    def test_graph_history_with_tool_gaps_is_probable_not_verified(self):
        case = InvestigationCase(
            user_input="x",
            evidence=[
                Evidence(type="graph", source="Graphify", summary="candidate"),
                Evidence(type="historical_case", source="DEN", summary="similar"),
                Evidence(type="gap", source="LogSearch", summary="no hits", content={"reason_code": "log_no_hits"}),
                Evidence(type="gap", source="Houyi", summary="auth failed", content={"reason_code": "sql_auth_failed"}),
            ],
        )

        bundle = EvidenceBundleBuilder().build(case)

        self.assertEqual("probable", bundle.diagnosis_level)
        self.assertIn("graph_candidates_found", bundle.evidence_grade_reasons)
        self.assertIn("historical_case_matched", bundle.evidence_grade_reasons)

    def test_context_log_hit_does_not_verify_diagnosis(self):
        case = InvestigationCase(
            user_input="x",
            evidence=[
                Evidence(type="log", source="LogSearch", summary="context", content={"reason_code": "log_context_found", "root_cause_confirmed": False}),
                Evidence(type="historical_case", source="DEN", summary="similar"),
            ],
        )

        bundle = EvidenceBundleBuilder().build(case)

        self.assertEqual("probable", bundle.diagnosis_level)
        self.assertIn("log_context_found", bundle.evidence_grade_reasons)

    def test_houyi_candidate_and_business_observation_do_not_verify(self):
        case = InvestigationCase(
            user_input="患者王小波今天上午提交订单失败",
            evidence=[
                Evidence(type="sql", source="Houyi", summary="candidates", content={"reason_code": "sql_success", "diagnostic_scope": "candidate_resolution", "root_cause_confirmed": False}),
                Evidence(type="sql", source="Houyi", summary="order status", content={"reason_code": "sql_success", "diagnostic_scope": "business_observation", "root_cause_confirmed": False}),
            ],
        )

        bundle = EvidenceBundleBuilder().build(case)

        self.assertEqual("insufficient", bundle.diagnosis_level)
        self.assertIn("sql_success", bundle.evidence_grade_reasons)

    def test_direct_sql_validation_can_verify(self):
        case = InvestigationCase(
            user_input="orderId=123456 clinical_situation too long",
            evidence=[
                Evidence(type="sql", source="Houyi", summary="field exceeds limit", content={"reason_code": "sql_success", "diagnostic_scope": "direct_sql_validation", "root_cause_confirmed": True}),
            ],
        )

        bundle = EvidenceBundleBuilder().build(case)

        self.assertEqual("verified", bundle.diagnosis_level)


if __name__ == "__main__":
    unittest.main()
