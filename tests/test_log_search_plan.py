from __future__ import annotations

import unittest

from models.support_diagnosis_models import SupportDiagnosisRequest
from services.case_builder import CaseBuilder
from services.log_search_plan import LogSearchPlanner


class LogSearchPlanTest(unittest.TestCase):
    def test_business_terms_include_register_no(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(
            message="今天上午 门诊流水号 ABC123 生成失败 timeout"
        ))

        plan = LogSearchPlanner().plan(case)

        self.assertIn("ABC123", plan.business_terms)

    def test_business_terms_include_enriched_order_id(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(
            message="今天上午 患者王小波提交订单失败 timeout"
        ))
        case.entities["order_id"] = "123456"

        plan = LogSearchPlanner().plan(case)

        self.assertIn("123456", plan.business_terms)


if __name__ == "__main__":
    unittest.main()
