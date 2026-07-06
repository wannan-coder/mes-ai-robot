from __future__ import annotations

import unittest

from models.support_diagnosis_models import InvestigationCase, SupportDiagnosisRequest
from services.case_builder import CaseBuilder
from tools.log_search import LogHit, LogSearchNode, LogSearchTool
from tools.log_search_adapter import FakeLogSearchAdapter
from tools.sanitizer import sanitize_text


class FakeLogSearchTool(LogSearchTool):
    @property
    def configured(self):
        return True

    async def search(self, time_window, keywords, service=None, trace_id=None, request_id=None, limit=50):
        return [LogHit(service="lc-pms", trace_id=trace_id or "tid-1", message=sanitize_text("Data too long token=abcdefghijklmnopqrstuvwxyz1234567890"))]


class FailingLogSearchTool(LogSearchTool):
    @property
    def configured(self):
        return True

    async def search(self, *args, **kwargs):
        raise RuntimeError("unknown query [query]")


class LogSearchTest(unittest.IsolatedAsyncioTestCase):
    async def test_disabled_by_default(self):
        case = InvestigationCase(user_input="报错", entities={"field": "clinical_situation"})
        evidence = await LogSearchNode(FakeLogSearchTool()).collect(case)
        self.assertEqual("gap", evidence[0].type)
        self.assertIn("disabled", evidence[0].summary)
        self.assertEqual("log_disabled", evidence[0].content["reason_code"])

    async def test_collects_hits_when_allowed(self):
        case = InvestigationCase(user_input="报错", time_window="今天上午", entities={"trace_id": "abc", "field": "clinical_situation"})
        evidence = await LogSearchNode(FakeLogSearchTool()).collect(case, allow_log_search=True)
        self.assertEqual("log", evidence[0].type)
        self.assertEqual("abc", evidence[0].content["hits"][0]["trace_id"])
        self.assertNotIn("abcdefghijklmnopqrstuvwxyz1234567890", evidence[0].content["hits"][0]["message"])
        self.assertEqual("trace_exact", evidence[0].content["plan"]["mode"])

    async def test_missing_config_returns_gap(self):
        case = InvestigationCase(user_input="报错", time_window="今天上午", entities={"field": "clinical_situation"})
        evidence = await LogSearchNode(LogSearchTool(base_url="", token="", index="")).collect(case, allow_log_search=True)
        self.assertEqual("gap", evidence[0].type)
        self.assertEqual("log_profile_missing", evidence[0].content["reason_code"])

    async def test_adapter_receives_query_and_tool_sanitizes_hits(self):
        adapter = FakeLogSearchAdapter([
            LogHit(service="lc-pms", trace_id="trace-1", message="failed token=abcdefghijklmnopqrstuvwxyz1234567890", raw={"cookie": "sessionid=abcdefghijklmnopqrstuvwxyz1234567890"})
        ])
        tool = LogSearchTool(adapter=adapter)

        hits = await tool.search("今天上午", ["clinical_situation"], trace_id="trace-1")

        self.assertEqual("trace-1", adapter.queries[0].trace_id)
        self.assertEqual(["clinical_situation"], adapter.queries[0].keywords)
        self.assertNotIn("abcdefghijklmnopqrstuvwxyz1234567890", hits[0].message)
        self.assertNotIn("abcdefghijklmnopqrstuvwxyz1234567890", hits[0].raw["cookie"])

    async def test_business_anchor_uses_business_keyword_plan(self):
        adapter = FakeLogSearchAdapter([])
        case = InvestigationCase(
            user_input="今天上午 patientId:4 报错 Data too long",
            time_window="今天上午",
            entities={"patient_id": "4", "error_type": "Data too long", "field": "clinical_situation"},
        )

        evidence = await LogSearchNode(LogSearchTool(adapter=adapter)).collect(case, allow_log_search=True)

        self.assertEqual("gap", evidence[0].type)
        self.assertEqual("log_no_hits", evidence[0].content["reason_code"])
        self.assertEqual("business_keyword", evidence[0].content["plan"]["mode"])
        self.assertEqual("今天上午", adapter.queries[0].time_window)
        self.assertIsNone(adapter.queries[0].trace_id)
        self.assertIn("4", adapter.queries[0].keywords)

    async def test_no_time_no_trace_defaults_to_recent_two_hours(self):
        adapter = FakeLogSearchAdapter([])
        case = InvestigationCase(
            user_input="报错 Data too long",
            entities={"error_type": "Data too long", "field": "clinical_situation"},
        )

        evidence = await LogSearchNode(LogSearchTool(adapter=adapter)).collect(case, allow_log_search=True)

        self.assertEqual("最近2小时", adapter.queries[0].time_window)
        self.assertEqual("最近2小时", evidence[0].content["plan"]["time_window"]["raw"])

    async def test_service_api_uses_service_api_keyword_plan(self):
        adapter = FakeLogSearchAdapter([])
        case = CaseBuilder().build(SupportDiagnosisRequest(
            message="今天上午 ares-api 请求门诊流水号接口 generateRegisterNo 超时，提示 timeout threshold 10 sec"
        ))

        evidence = await LogSearchNode(LogSearchTool(adapter=adapter)).collect(case, allow_log_search=True)

        self.assertEqual("service_api_keyword", evidence[0].content["plan"]["mode"])
        self.assertEqual("ares-api", adapter.queries[0].service)
        self.assertIn("generateRegisterNo", adapter.queries[0].keywords)

    async def test_query_failure_is_not_reported_as_no_hits(self):
        case = InvestigationCase(user_input="今天上午 traceId:abc timeout", time_window="今天上午", entities={"trace_id": "abc", "error_type": "timeout"})

        evidence = await LogSearchNode(FailingLogSearchTool()).collect(case, allow_log_search=True)

        self.assertEqual("gap", evidence[0].type)
        self.assertEqual("log_query_failed", evidence[0].content["reason_code"])

    async def test_query_without_keywords_or_anchor_is_too_broad(self):
        case = InvestigationCase(user_input="今天上午", time_window="今天上午")

        evidence = await LogSearchNode(FakeLogSearchTool()).collect(case, allow_log_search=True)

        self.assertEqual("log_query_too_broad", evidence[0].content["reason_code"])

if __name__ == "__main__":
    unittest.main()
