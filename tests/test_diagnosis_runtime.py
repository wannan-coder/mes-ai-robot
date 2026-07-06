from __future__ import annotations

import unittest

from models.support_diagnosis_models import Evidence, SupportDiagnosisRequest
from services.diagnosis_runtime import DiagnosisRuntime


class FakeHistoricalRetriever:
    def retrieve(self, case):
        return [Evidence(type="historical_case", source="DEN-26993", summary="clinical_situation too long")]


class FakeGraphRAGLocator:
    async def locate(self, case):
        return [Evidence(type="graph", source="Graphify", summary="located mapper", supports=["AcePatientsVisitMapper"])]


class SpyLogNode:
    def __init__(self):
        self.called = False

    async def collect(self, case, allow_log_search=False):
        self.called = allow_log_search
        return [Evidence(type="gap", source="LogSearch", summary="Log search disabled")]


class SpyHouyiVerifier:
    def __init__(self):
        self.called = False

    async def execute_template(self, template_name, params, allow_sql=False):
        self.called = allow_sql
        return Evidence(type="gap", source="Houyi", summary="Houyi SQL execution disabled")


class DiagnosisRuntimeTest(unittest.IsolatedAsyncioTestCase):
    async def test_sparse_message_skips_tools(self):
        hist = FakeHistoricalRetriever()
        log = SpyLogNode()
        runtime = DiagnosisRuntime(historical_retriever=hist, log_search_node=log)
        response = await runtime.run(SupportDiagnosisRequest(message="问题"))
        self.assertEqual("need_more_info", response.stage)
        self.assertEqual([], response.evidence)

    async def test_den_like_message_collects_evidence(self):
        log = SpyLogNode()
        houyi = SpyHouyiVerifier()
        runtime = DiagnosisRuntime(
            historical_retriever=FakeHistoricalRetriever(),
            graphrag_locator=FakeGraphRAGLocator(),
            log_search_node=log,
            houyi_verifier=houyi,
        )
        response = await runtime.run(SupportDiagnosisRequest(
            message="今天上午 patientId=54748 重启订单报错 Data too long for column clinical_situation"
        ))
        self.assertEqual("medium", response.confidence)
        self.assertFalse(log.called)
        self.assertFalse(houyi.called)


if __name__ == "__main__":
    unittest.main()
