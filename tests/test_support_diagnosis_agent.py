from __future__ import annotations

import unittest

from agents.support_diagnosis import SupportDiagnosisAgent
from models.support_diagnosis_models import DiagnosisResponse, Evidence, SupportDiagnosisRequest


class FakeRuntime:
    async def run(self, request):
        return DiagnosisResponse(
            case_id="case-1",
            summary="root cause",
            confidence="medium",
            evidence=[Evidence(type="gap", source="LogSearch", summary="disabled")],
            missing_slots=["time_window"],
            next_actions=["补充时间窗口"],
        )


class SupportDiagnosisAgentTest(unittest.IsolatedAsyncioTestCase):
    async def test_diagnose_uses_runtime(self):
        response = await SupportDiagnosisAgent(FakeRuntime()).diagnose(SupportDiagnosisRequest(message="x"))
        self.assertEqual("case-1", response.case_id)

    async def test_render_markdown_contains_key_fields(self):
        agent = SupportDiagnosisAgent(FakeRuntime())
        response = await agent.diagnose(SupportDiagnosisRequest(message="x"))
        markdown = agent.render_markdown(response)
        self.assertIn("置信度", markdown)
        self.assertIn("LogSearch", markdown)
        self.assertIn("time_window", markdown)


if __name__ == "__main__":
    unittest.main()
