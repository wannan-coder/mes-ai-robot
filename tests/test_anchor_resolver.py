from __future__ import annotations

import unittest

from models.support_diagnosis_models import Evidence, InvestigationCase, SupportDiagnosisRequest
from services.anchor_resolver import AnchorResolver
from services.case_builder import CaseBuilder


class AnchorResolverTest(unittest.TestCase):
    def test_strong_anchor_from_case(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(message="今天上午 orderId=123456 保存失败"))

        anchors = AnchorResolver().resolve_from_case(case)

        self.assertTrue(any(item.name == "order_id" and item.value == "123456" and item.strength == "strong" for item in anchors))

    def test_weak_anchor_from_patient_name(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(message="患者王小波今天上午提交订单失败"))

        anchors = AnchorResolver().resolve_from_case(case)

        self.assertTrue(any(item.name == "patient_name" and item.value == "王小波" and item.strength == "weak" for item in anchors))
        self.assertFalse(AnchorResolver().has_strong_anchor(case))

    def test_unique_sql_row_becomes_strong_anchor(self):
        evidence = Evidence(
            type="sql",
            source="Houyi",
            summary="order found",
            content={"template": "order_status_by_order_id", "data": [{"id": 123456, "patients_id": 4, "visit_id": 9}]},
        )

        anchors = AnchorResolver().resolve_from_evidence([evidence])

        self.assertTrue(any(item.name == "order_id" and item.value == "123456" and item.source == "sql" for item in anchors))
        self.assertTrue(any(item.name == "patient_id" and item.value == "4" for item in anchors))
        self.assertTrue(any(item.name == "visit_id" and item.value == "9" for item in anchors))

    def test_multiple_sql_rows_do_not_confirm_anchor(self):
        evidence = Evidence(
            type="sql",
            source="Houyi",
            summary="candidates",
            content={"data": [{"patients_id": 1}, {"patients_id": 2}]},
        )

        self.assertEqual([], AnchorResolver().resolve_from_evidence([evidence]))

    def test_log_hit_extracts_business_id(self):
        evidence = Evidence(
            type="log",
            source="LogSearch",
            summary="Found 1 diagnostic log hits",
            content={"hits": [{"trace_id": "trace-1", "message": "orderId=123456 requestId=req-1 timeout"}]},
        )

        anchors = AnchorResolver().resolve_from_evidence([evidence])

        self.assertTrue(any(item.name == "order_id" and item.value == "123456" for item in anchors))
        self.assertTrue(any(item.name == "request_id" and item.value == "req-1" for item in anchors))
        self.assertTrue(any(item.name == "trace_id" and item.value == "trace-1" for item in anchors))

    def test_historical_case_never_enriches_current_anchor(self):
        evidence = Evidence(type="historical_case", source="DiagnosisMemory", summary="old patientId=1")

        self.assertEqual([], AnchorResolver().resolve_from_evidence([evidence]))


if __name__ == "__main__":
    unittest.main()
