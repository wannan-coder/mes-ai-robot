from __future__ import annotations

import unittest

from models.support_diagnosis_models import Evidence, SupportDiagnosisRequest
from services.diagnosis_runtime import DiagnosisRuntime


class FakeGraphRAGLocator:
    async def locate(self, case):
        return [Evidence(
            type="graph",
            source="Graphify",
            summary="Located VisitOrderController, VisitOrderFacadeService and AcePatientsVisitMapper",
            supports=["VisitOrderController.addVisitBraceOrder", "VisitOrderFacadeService.saveVisitBraceOrder", "AcePatientsVisitMapper.clinical_situation"],
        )]


class SupportDiagnosisMvpTest(unittest.IsolatedAsyncioTestCase):
    async def test_den_26993_like_lightweight_diagnosis(self):
        runtime = DiagnosisRuntime(graphrag_locator=FakeGraphRAGLocator())
        response = await runtime.run(SupportDiagnosisRequest(
            message="患者许欢 patientId=54748 今天上午提交重启订单报错，提示 Data too long for column clinical_situation"
        ))
        evidence_types = {item.type for item in response.evidence}
        self.assertIn("historical_case", evidence_types)
        self.assertIn("graph", evidence_types)
        self.assertIn("gap", evidence_types)
        self.assertIn("clinical", response.summary.lower())
        self.assertTrue(any("LogSearch" == item.source for item in response.evidence))
        self.assertTrue(any("Houyi" == item.source for item in response.evidence))

    async def test_default_safety_options_do_not_enable_log_or_sql(self):
        runtime = DiagnosisRuntime(graphrag_locator=FakeGraphRAGLocator())
        response = await runtime.run(SupportDiagnosisRequest(
            message="今天上午 patientId=54748 Data too long for column clinical_situation"
        ))
        gaps = [item.summary for item in response.evidence if item.type == "gap"]
        self.assertIn("Log search disabled", gaps)
        self.assertIn("Houyi SQL execution disabled", gaps)


if __name__ == "__main__":
    unittest.main()
