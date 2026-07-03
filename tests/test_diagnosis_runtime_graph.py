from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from models.support_diagnosis_models import DiagnosisResponse, Evidence, InvestigationCase, SupportDiagnosisRequest
from services.diagnosis_runtime_graph import DiagnosisRuntimeGraph
from services.diagnosis_store import DiagnosisStore
from services.knowledge_store import KnowledgeStore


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
        if allow_log_search:
            return [Evidence(type="log", source="LogSearch", summary="found logs")]
        return [Evidence(type="gap", source="LogSearch", summary="Log search disabled")]


class SpyHouyiVerifier:
    def __init__(self):
        self.called = False

    async def execute_template(self, template_name, params, allow_sql=False):
        self.called = True
        return Evidence(type="sql", source="Houyi", summary="verified")


class BrokenStore(DiagnosisStore):
    def __init__(self):
        pass

    def find_recent_cases(self, limit=10):
        return []

    def save_case(self, case, response=None):
        raise RuntimeError("disk full")

    def save_evidence(self, case_id, evidence_items):
        raise RuntimeError("disk full")


class DiagnosisRuntimeGraphTest(unittest.IsolatedAsyncioTestCase):
    def _runtime(self, **kwargs):
        return DiagnosisRuntimeGraph(
            historical_retriever=kwargs.get("historical_retriever", FakeHistoricalRetriever()),
            graphrag_locator=kwargs.get("graphrag_locator", FakeGraphRAGLocator()),
            log_search_node=kwargs.get("log_search_node", SpyLogNode()),
            houyi_verifier=kwargs.get("houyi_verifier", SpyHouyiVerifier()),
            diagnosis_store=kwargs.get("diagnosis_store"),
            knowledge_store=kwargs.get("knowledge_store"),
            auto_ingest=False,
        )

    async def test_sparse_message_goes_to_need_more_info(self):
        log = SpyLogNode()
        runtime = self._runtime(log_search_node=log)

        response = await runtime.run(SupportDiagnosisRequest(message="问题"))

        self.assertEqual("need_more_info", response.stage)
        self.assertEqual([], response.evidence)
        self.assertFalse(log.called)

    async def test_evidence_from_history_and_graph_gives_high_confidence(self):
        log = SpyLogNode()
        houyi = SpyHouyiVerifier()
        runtime = self._runtime(log_search_node=log, houyi_verifier=houyi)

        response = await runtime.run(SupportDiagnosisRequest(
            message="今天上午 patientId=54748 重启订单报错 Data too long for column clinical_situation"
        ))

        self.assertEqual("high", response.confidence)
        self.assertFalse(log.called)
        self.assertFalse(houyi.called)

    async def test_allow_log_search_calls_log_node(self):
        log = SpyLogNode()
        runtime = self._runtime(log_search_node=log)

        response = await runtime.run(SupportDiagnosisRequest(
            message="今天上午 patientId=54748 报错 Data too long",
            options={"allow_log_search": True},
        ))

        self.assertTrue(log.called)
        self.assertTrue(any(item.type == "log" for item in response.evidence))

    async def test_persist_failure_returns_gap_not_exception(self):
        runtime = self._runtime(diagnosis_store=BrokenStore())

        response = await runtime.run(SupportDiagnosisRequest(
            message="今天上午 patientId=54748 报错 Data too long"
        ))

        self.assertTrue(any(item.source == "DiagnosisStore" for item in response.evidence))



    async def test_runtime_exposes_backend_name(self):
        runtime = self._runtime()

        self.assertIn(runtime.backend, {"langgraph", "sequential"})

    async def test_similar_case_memory_becomes_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = DiagnosisStore(Path(tmp) / "diagnosis.db")
            previous = InvestigationCase(
                case_id="case-memory",
                user_input="patientId=54748 Data too long clinical_situation",
                entities={"patient_id": "54748", "field": "clinical_situation"},
            )
            store.save_case(previous, DiagnosisResponse(case_id=previous.case_id, summary="历史诊断命中 clinical_situation 长度超限"))
            runtime = self._runtime(diagnosis_store=store)

            response = await runtime.run(SupportDiagnosisRequest(
                message="今天上午 patientId=54748 报错 Data too long for column clinical_situation"
            ))

            self.assertTrue(any(item.source == "DiagnosisMemory" for item in response.evidence))


class SupportDiagnosisPersistenceTest(unittest.IsolatedAsyncioTestCase):
    async def test_runtime_persists_case_and_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "diagnosis.db"
            store = DiagnosisStore(db_path)
            runtime = DiagnosisRuntimeGraph(
                historical_retriever=FakeHistoricalRetriever(),
                graphrag_locator=FakeGraphRAGLocator(),
                log_search_node=SpyLogNode(),
                houyi_verifier=SpyHouyiVerifier(),
                diagnosis_store=store,
                knowledge_store=KnowledgeStore(db_path),
                auto_ingest=False,
            )

            response = await runtime.run(SupportDiagnosisRequest(
                message="今天上午 patientId=54748 重启订单报错 Data too long for column clinical_situation"
            ))

            saved = store.get_case(response.case_id)
            self.assertIsNotNone(saved)
            self.assertGreaterEqual(len(saved["evidence"]), 2)


if __name__ == "__main__":
    unittest.main()
