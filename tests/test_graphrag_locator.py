from __future__ import annotations

import unittest

from models.support_diagnosis_models import InvestigationCase
from tools.graphrag_locator import GraphRAGLocator


class FakeGraphifyTool:
    async def find_related_modules(self, keywords):
        return [
            {"label": "addVisitBraceOrder", "source_file": "VisitOrderController.java"},
            {"label": "saveVisitBraceOrder", "source_file": "VisitOrderFacadeService.java"},
            {"label": "AcePatientsVisitMapper", "source_file": "AcePatientsVisitMapper.xml"},
        ]


class BrokenGraphifyTool:
    async def find_related_modules(self, keywords):
        raise FileNotFoundError("missing graph")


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


if __name__ == "__main__":
    unittest.main()
