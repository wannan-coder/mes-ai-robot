from __future__ import annotations

import unittest

from models.support_diagnosis_models import InvestigationCase
from tools.graphrag_locator import GraphRAGLocator


class FakeGraphifyTool:
    def __init__(self):
        self.keywords = []

    async def find_related_modules(self, keywords):
        self.keywords = keywords
        return [
            {"label": "addVisitBraceOrder", "source_file": "VisitOrderController.java"},
            {"label": "saveVisitBraceOrder", "source_file": "VisitOrderFacadeService.java"},
            {"label": "AcePatientsVisitMapper", "source_file": "AcePatientsVisitMapper.xml"},
        ]


class BrokenGraphifyTool:
    async def find_related_modules(self, keywords):
        raise FileNotFoundError("missing graph")


class MixedGraphifyTool:
    def __init__(self):
        self.keywords = []

    async def find_related_modules(self, keywords):
        self.keywords = keywords
        return [
            {"label": "API 错误类问题报告模板", "source_file": "mes-ai-robot/skills_runtime/report_templates.py"},
            {"label": "ShunfengRegisterNoClient.generateRegisterNo", "source_file": "ares-api/src/ShunfengRegisterNoClient.java"},
        ]


class TemplateOnlyGraphifyTool:
    async def find_related_modules(self, keywords):
        return [
            {"label": "API 错误类问题报告模板", "source_file": "mes-ai-robot/skills_runtime/report_templates.py"},
        ]


class GraphRAGLocatorTest(unittest.IsolatedAsyncioTestCase):
    async def test_returns_graph_evidence(self):
        case = InvestigationCase(user_input="重启订单报错", entities={"field": "clinical_situation"})
        evidence = await GraphRAGLocator(FakeGraphifyTool()).locate(case)
        self.assertEqual("graph", evidence[0].type)
        self.assertIn("addVisitBraceOrder", evidence[0].supports)
        self.assertTrue(evidence[0].content["candidate_only"])
        self.assertEqual("graph_candidates_found", evidence[0].content["reason_code"])

    async def test_returns_gap_when_graph_missing(self):
        case = InvestigationCase(user_input="重启订单报错", entities={"field": "clinical_situation"})
        evidence = await GraphRAGLocator(BrokenGraphifyTool()).locate(case)
        self.assertEqual("gap", evidence[0].type)
        self.assertIn("not configured", evidence[0].summary)
        self.assertEqual("graph_unavailable", evidence[0].content["reason_code"])

    async def test_external_timeout_keywords_and_filters_template_candidates(self):
        tool = MixedGraphifyTool()
        case = InvestigationCase(
            user_input="最近半小时 ares-api generateRegisterNo 调顺丰接口超时",
            entities={
                "service": "ares-api",
                "api_name": "generateRegisterNo",
                "external_service": "顺丰",
                "problem_family": "external_api_timeout",
                "error_type": "超时",
            },
        )

        evidence = await GraphRAGLocator(tool).locate(case)

        self.assertIn("generateRegisterNo", tool.keywords)
        self.assertIn("顺丰", tool.keywords)
        self.assertIn("timeout", tool.keywords)
        self.assertEqual("graph_candidates_found", evidence[0].content["reason_code"])
        self.assertEqual(["ares-api/src/ShunfengRegisterNoClient.java"], evidence[0].content["source_files"])
        self.assertEqual(1, evidence[0].content["filtered_low_value_count"])

    async def test_template_only_candidates_are_marked_low_value(self):
        case = InvestigationCase(user_input="接口超时", entities={"error_type": "超时"})

        evidence = await GraphRAGLocator(TemplateOnlyGraphifyTool()).locate(case)

        self.assertEqual("graph_low_value_candidate", evidence[0].content["reason_code"])
        self.assertLess(evidence[0].confidence, 0.5)

    async def test_enriched_business_terms_are_graph_keywords(self):
        tool = FakeGraphifyTool()
        case = InvestigationCase(
            user_input="门诊流水号 ABC123 生成失败",
            entities={"api_name": "generateRegisterNo", "register_no": "ABC123", "order_id": "123456"},
        )

        await GraphRAGLocator(tool).locate(case)

        self.assertIn("ABC123", tool.keywords)
        self.assertIn("123456", tool.keywords)


if __name__ == "__main__":
    unittest.main()
