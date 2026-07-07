from __future__ import annotations

import unittest

from models.support_diagnosis_models import Evidence, SupportDiagnosisRequest
from services.case_builder import CaseBuilder
from services.evidence_planner import EvidencePlanner, InvestigationAction


class EvidencePlannerTest(unittest.TestCase):
    def test_patient_name_plans_houyi_anchor(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(message="患者王小波今天上午提交订单失败"))

        action = EvidencePlanner().plan_next(case, [])

        self.assertEqual("houyi_anchor", action.tool)

    def test_order_id_plans_houyi_observe(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(message="今天上午 orderId=123456 提交订单失败"))

        action = EvidencePlanner().plan_next(case, [])

        self.assertEqual("houyi_observe", action.tool)

    def test_service_api_plans_log_search(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(message="最近半小时 ares-api generateRegisterNo 调顺丰接口超时"))

        action = EvidencePlanner().plan_next(case, [])

        self.assertEqual("log_search", action.tool)

    def test_existing_log_gap_without_new_business_does_not_repeat_log(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(message="最近半小时 ares-api generateRegisterNo 调顺丰接口超时"))
        evidence = [Evidence(type="gap", source="LogSearch", summary="no hits", content={"reason_code": "log_no_hits"})]

        action = EvidencePlanner().plan_next(case, evidence)

        self.assertNotEqual("log_search", action.tool)

    def test_sql_enriched_business_anchor_can_trigger_log_search(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(message="今天上午 orderId=123456 提交订单失败"))
        history = [InvestigationAction("houyi_observe", "already observed")]

        action = EvidencePlanner().plan_next(case, [], history)

        self.assertEqual("log_search", action.tool)

    def test_multiple_candidates_stop_for_confirmation(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(message="患者王小波今天上午提交订单失败"))
        evidence = [Evidence(type="sql", source="Houyi", summary="candidates", content={"diagnostic_scope": "candidate_resolution", "data": [{"id": 1}, {"id": 2}]})]

        action = EvidencePlanner().plan_next(case, evidence)

        self.assertEqual("stop", action.tool)
        self.assertIn("confirmation", action.reason)


if __name__ == "__main__":
    unittest.main()
