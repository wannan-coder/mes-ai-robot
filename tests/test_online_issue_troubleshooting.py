from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from agents.online_issue_troubleshooting import OnlineIssueTroubleshootingAgent
from tools.code_search import CodeSearchTool


class HumanMessage:
    def __init__(self, content: str):
        self.content = content


class OnlineIssueTroubleshootingAgentTest(unittest.IsolatedAsyncioTestCase):
    async def test_extract_clues_has_minimum_categories(self):
        agent = OnlineIssueTroubleshootingAgent(llm=object(), code_search_tool=CodeSearchTool([]))

        clues = await agent.extract_clues(
            "帮我排查 2026-05-31 10:00~10:30 orderId=ORD12345 状态异常，traceId=abc123"
        )

        self.assertTrue(agent.has_minimum_clues(clues))
        self.assertIn("orderId", clues.business_ids)
        self.assertIn("abc123", clues.trace_ids)
        self.assertTrue(clues.time_window)
        self.assertTrue(clues.symptom)

    async def test_process_asks_for_missing_clues_via_new_entry(self):
        agent = OnlineIssueTroubleshootingAgent(llm=object(), code_search_tool=CodeSearchTool([]))

        result = await agent.process(
            {
                "messages": [HumanMessage(content="线上好像有点问题")],
                "sub_results": {},
            }
        )

        output = result["sub_results"]["online_issue_troubleshooting"]
        self.assertIn("技术支持诊断结果", output)
        self.assertIn("time_window", output)
        self.assertIn("business_anchor", output)

    async def test_process_returns_support_diagnosis_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "order_service.py"
            source.write_text(
                "class OrderService:\n"
                "    def handle(self):\n"
                "        return 'ORD12345 abnormal status'\n",
                encoding="utf-8",
            )

            agent = OnlineIssueTroubleshootingAgent(
                llm=object(),
                code_search_tool=CodeSearchTool([str(root)]),
            )

            result = await agent.process(
                {
                    "messages": [
                        HumanMessage(
                            content="排查 2026-05-31 10:00~10:30 patientId=54748 orderId=ORD12345 状态异常 Data too long for column clinical_situation"
                        )
                    ],
                    "sub_results": {},
                }
            )

            output = result["sub_results"]["online_issue_troubleshooting"]
            self.assertIn("技术支持诊断结果", output)
            self.assertIn("Graphify", output)
            self.assertIn("Houyi", output)


if __name__ == "__main__":
    unittest.main()

