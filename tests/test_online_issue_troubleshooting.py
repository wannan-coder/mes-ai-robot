from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from langchain_core.messages import HumanMessage

from agents.online_issue_troubleshooting import OnlineIssueTroubleshootingAgent
from tools.code_search import CodeSearchTool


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

    async def test_process_asks_for_missing_clues(self):
        agent = OnlineIssueTroubleshootingAgent(llm=object(), code_search_tool=CodeSearchTool([]))

        result = await agent.process(
            {
                "messages": [HumanMessage(content="线上好像有点问题")],
                "sub_results": {},
            }
        )

        output = result["sub_results"]["online_issue_troubleshooting"]
        self.assertIn("needs at least 2", output)
        self.assertIn("Missing:", output)

    async def test_process_returns_phase_one_report_with_code_hits(self):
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
                            content="排查 2026-05-31 10:00~10:30 orderId=ORD12345 状态异常"
                        )
                    ],
                    "sub_results": {},
                }
            )

            output = result["sub_results"]["online_issue_troubleshooting"]
            self.assertIn("Online Issue Troubleshooting Report", output)
            self.assertIn("order_service.py", output)
            self.assertIn("Log platform search is not connected", output)
            self.assertIn("Houyi read-only SQL verification is not connected", output)


if __name__ == "__main__":
    unittest.main()
