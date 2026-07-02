from __future__ import annotations

import unittest

from models.support_diagnosis_models import InvestigationCase
from tools.log_search import LogHit, LogSearchNode, LogSearchTool
from tools.sanitizer import sanitize_text


class FakeLogSearchTool(LogSearchTool):
    async def search(self, time_window, keywords, service=None, trace_id=None, limit=50):
        return [LogHit(service="lc-pms", trace_id=trace_id or "tid-1", message=sanitize_text("Data too long token=abcdefghijklmnopqrstuvwxyz1234567890"))]


class LogSearchTest(unittest.IsolatedAsyncioTestCase):
    async def test_disabled_by_default(self):
        case = InvestigationCase(user_input="报错", entities={"field": "clinical_situation"})
        evidence = await LogSearchNode(FakeLogSearchTool()).collect(case)
        self.assertEqual("gap", evidence[0].type)
        self.assertIn("disabled", evidence[0].summary)

    async def test_collects_hits_when_allowed(self):
        case = InvestigationCase(user_input="报错", time_window="今天上午", entities={"trace_id": "abc", "field": "clinical_situation"})
        evidence = await LogSearchNode(FakeLogSearchTool()).collect(case, allow_log_search=True)
        self.assertEqual("log", evidence[0].type)
        self.assertEqual("abc", evidence[0].content["hits"][0]["trace_id"])
        self.assertNotIn("abcdefghijklmnopqrstuvwxyz1234567890", evidence[0].content["hits"][0]["message"])

    async def test_missing_config_returns_gap(self):
        case = InvestigationCase(user_input="报错", time_window="今天上午", entities={"field": "clinical_situation"})
        evidence = await LogSearchNode(LogSearchTool(base_url="", token="", index="")).collect(case, allow_log_search=True)
        self.assertEqual("gap", evidence[0].type)
        self.assertIn("not connected", evidence[0].summary)


if __name__ == "__main__":
    unittest.main()
