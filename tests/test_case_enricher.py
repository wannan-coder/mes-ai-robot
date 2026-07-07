from __future__ import annotations

import unittest

from models.support_diagnosis_models import Evidence, SupportDiagnosisRequest
from services.case_builder import CaseBuilder
from services.case_enricher import CaseEnricher


class CaseEnricherTest(unittest.TestCase):
    def test_unique_sql_row_enriches_business_ids(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(message="患者王小波今天上午提交订单失败"))
        evidence = Evidence(
            type="sql",
            source="Houyi",
            summary="order found",
            content={"template": "order_status_by_order_id", "data": [{"id": 123456, "patients_id": 4, "visit_id": 9}]},
        )

        added = CaseEnricher().enrich(case, [evidence])

        self.assertTrue(any(item.name == "order_id" for item in added))
        self.assertEqual("123456", case.entities["order_id"])
        self.assertEqual("4", case.entities["patient_id"])
        self.assertEqual("9", case.entities["visit_id"])
        self.assertEqual("123456", case.clues.order_id.value)

    def test_multiple_candidates_require_confirmation(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(message="患者王小波今天上午提交订单失败"))
        evidence = Evidence(
            type="sql",
            source="Houyi",
            summary="candidate patients",
            content={"diagnostic_scope": "candidate_resolution", "data": [{"id": 1}, {"id": 2}]},
        )

        added = CaseEnricher().enrich(case, [evidence])

        self.assertEqual([], added)
        self.assertNotIn("patient_id", case.entities)
        self.assertIn("confirm_business_anchor", case.missing_slots)

    def test_historical_case_does_not_enrich(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(message="今天上午提交订单失败"))
        evidence = Evidence(type="historical_case", source="DiagnosisMemory", summary="old patientId=1")

        added = CaseEnricher().enrich(case, [evidence])

        self.assertEqual([], added)
        self.assertNotIn("patient_id", case.entities)


if __name__ == "__main__":
    unittest.main()
