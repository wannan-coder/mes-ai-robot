from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from models.support_diagnosis_models import DiagnosisResponse, Evidence, InvestigationCase, SupportDiagnosisRequest
from services.diagnosis_runtime_graph import DiagnosisRuntimeGraph
from services.diagnosis_store import DiagnosisStore
from services.knowledge_store import KnowledgeStore
from services.query_expander import StructuredQueryExpander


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


class NoHitLogNode:
    async def collect(self, case, allow_log_search=False):
        return [Evidence(
            type="gap",
            source="LogSearch",
            summary="Log query returned no hits",
            content={"reason_code": "log_no_hits", "plan": {"mode": "keyword_time"}},
        )]


class SpyHouyiVerifier:
    def __init__(self):
        self.called = False
        self.template_name = ""
        self.params = {}

    async def execute_template(self, template_name, params, allow_sql=False):
        self.called = True
        self.template_name = template_name
        self.params = params
        return Evidence(type="sql", source="Houyi", summary="verified")


class AuthFailedHouyiVerifier:
    async def execute_template(self, template_name, params, allow_sql=False):
        return Evidence(
            type="gap",
            source="Houyi",
            summary="Houyi SQL execution failed",
            content={"reason_code": "sql_auth_failed", "error": "not authenticated"},
        )


class TextToSQLHouyiVerifier:
    def __init__(self):
        self.called = False

    async def execute_template(self, template_name, params, allow_sql=False):
        raise AssertionError("fixed template should not be used")

    async def execute_text_to_sql(self, case, allow_sql=False):
        self.called = True
        return [
            Evidence(
                type="sql",
                source="Houyi",
                summary="schema observed",
                content={"reason_code": "sql_schema_observed", "root_cause_confirmed": False},
            ),
            Evidence(
                type="gap",
                source="Houyi",
                summary="missing business id",
                content={"reason_code": "sql_template_not_applicable"},
            ),
        ]


class FakeQueryExpander:
    async def expand_case(self, case):
        case.entities["external_service"] = "顺丰"
        return case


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
            query_expander=kwargs.get("query_expander", StructuredQueryExpander(enabled=False)),
            auto_ingest=False,
        )

    async def _stream_events(self, runtime, request):
        return [event async for event in runtime.run_stream(request)]

    async def test_sparse_message_goes_to_need_more_info(self):
        log = SpyLogNode()
        runtime = self._runtime(log_search_node=log)

        response = await runtime.run(SupportDiagnosisRequest(message="问题"))

        self.assertEqual("need_more_info", response.stage)
        self.assertEqual([], response.evidence)
        self.assertFalse(log.called)

    async def test_evidence_from_history_and_graph_without_direct_evidence_is_medium(self):
        log = SpyLogNode()
        houyi = SpyHouyiVerifier()
        runtime = self._runtime(log_search_node=log, houyi_verifier=houyi)

        response = await runtime.run(SupportDiagnosisRequest(
            message="今天上午 patientId=54748 重启订单报错 Data too long for column clinical_situation"
        ))

        self.assertEqual("medium", response.confidence)
        self.assertEqual("probable", response.diagnosis_level)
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
        self.assertIn(response.diagnosis_level, {"verified", "probable"})

    async def test_persist_failure_returns_gap_not_exception(self):
        runtime = self._runtime(diagnosis_store=BrokenStore())

        response = await runtime.run(SupportDiagnosisRequest(
            message="今天上午 patientId=54748 报错 Data too long"
        ))

        self.assertTrue(any(item.source == "DiagnosisStore" for item in response.evidence))



    async def test_runtime_exposes_backend_name(self):
        runtime = self._runtime()

        self.assertIn(runtime.backend, {"langgraph", "sequential"})

    async def test_case_build_applies_query_expander(self):
        runtime = self._runtime(query_expander=FakeQueryExpander())

        result = await runtime._case_build({
            "request": SupportDiagnosisRequest(message="最近半小时 ares-api generateRegisterNo timeout"),
        })

        self.assertEqual("顺丰", result["case"].entities["external_service"])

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
            memory = next(item for item in response.evidence if item.source == "DiagnosisMemory")
            self.assertTrue(memory.content["historical_only"])
            self.assertIn("case-memory", memory.summary)

    async def test_memory_evidence_does_not_expose_old_response_business_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = DiagnosisStore(Path(tmp) / "diagnosis.db")
            previous = InvestigationCase(
                case_id="case-old",
                user_input="patientId=1 Data too long clinical_situation",
                entities={"patient_id": "1", "field": "clinical_situation"},
            )
            store.save_case(previous, DiagnosisResponse(case_id=previous.case_id, summary="用户 patientId:1 已确认字段超限"))
            runtime = self._runtime(diagnosis_store=store)

            response = await runtime.run(SupportDiagnosisRequest(
                message="今天上午 patientId:4 报错 Data too long for column clinical_situation"
            ))

            memory = next(item for item in response.evidence if item.source == "DiagnosisMemory")
            self.assertNotIn("patientId:1", memory.summary)
            self.assertTrue(memory.content["historical_only"])
            self.assertNotIn("response", memory.content["matched_reason"])

    async def test_patient_id_4_is_not_polluted_by_historical_patient_id_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = DiagnosisStore(Path(tmp) / "diagnosis.db")
            previous = InvestigationCase(
                case_id="case-old-patient-1",
                user_input="patientId=1 Data too long clinical_situation",
                entities={"patient_id": "1", "field": "clinical_situation"},
            )
            store.save_case(previous, DiagnosisResponse(case_id=previous.case_id, summary="用户 patientId:1 已确认字段超限"))
            runtime = self._runtime(diagnosis_store=store, log_search_node=NoHitLogNode())

            response = await runtime.run(SupportDiagnosisRequest(
                message="今天上午 patientId:4 提交订单报错，提示 Data too long for column clinical_situation",
                options={"allow_log_search": True, "allow_sql": True},
            ))

            saved = store.get_case(response.case_id)
            self.assertEqual("4", saved["entities"]["patient_id"])
            self.assertNotIn("trace_id", saved["entities"])
            self.assertNotIn("当前 patientId:1", response.summary)
            self.assertEqual("verified", response.diagnosis_level)
            self.assertTrue(any(item.content.get("reason_code") == "log_no_hits" for item in response.evidence if item.source == "LogSearch"))
            self.assertIn("重新检索日志", " ".join(response.next_actions))

    async def test_lsmes_663_tool_gaps_keep_result_probable(self):
        runtime = self._runtime(log_search_node=NoHitLogNode(), houyi_verifier=AuthFailedHouyiVerifier())

        response = await runtime.run(SupportDiagnosisRequest(
            message="今天上午 patientId:4 提交订单报错，提示 Data too long for column clinical_situation",
            options={"allow_log_search": True, "allow_sql": True},
        ))

        self.assertEqual("probable", response.diagnosis_level)
        self.assertEqual("medium", response.confidence)
        self.assertIn("根因倾向", response.summary)
        self.assertNotIn("已确认根因", response.summary)
        self.assertTrue(any(item.content.get("reason_code") == "log_no_hits" for item in response.evidence if item.source == "LogSearch"))
        self.assertTrue(any(item.content.get("reason_code") == "sql_auth_failed" for item in response.evidence if item.source == "Houyi"))
        actions = " ".join(response.next_actions)
        self.assertIn("重新登录 Houyi CLI", actions)
        self.assertIn("重新检索日志", actions)

    async def test_patient_field_uses_houyi_field_length_template(self):
        houyi = SpyHouyiVerifier()
        runtime = self._runtime(houyi_verifier=houyi)

        await runtime.run(SupportDiagnosisRequest(
            message="最近 patientId:73657 clinical_situation 字段长度核对",
            options={"allow_sql": True},
        ))

        self.assertTrue(houyi.called)
        self.assertEqual("visit_field_length_by_patient_id", houyi.template_name)
        self.assertEqual("clinical_situation", houyi.params["field"])
        self.assertEqual("73657", houyi.params["patient_id"])

    async def test_order_field_uses_houyi_field_length_template(self):
        houyi = SpyHouyiVerifier()
        runtime = self._runtime(houyi_verifier=houyi)

        await runtime.run(SupportDiagnosisRequest(
            message="今天上午订单 orderId:123456 保存失败，错误是 clinical_situation too long",
            options={"allow_sql": True},
        ))

        self.assertTrue(houyi.called)
        self.assertEqual("visit_field_length_by_order_id", houyi.template_name)
        self.assertEqual("clinical_situation", houyi.params["field"])
        self.assertEqual("123456", houyi.params["order_id"])

    async def test_timeout_without_business_anchor_marks_houyi_not_applicable(self):
        runtime = self._runtime(log_search_node=NoHitLogNode())

        response = await runtime.run(SupportDiagnosisRequest(
            message="今天上午 ares-api 请求门诊流水号接口 generateRegisterNo 超时，提示 timeout threshold 10 sec",
            options={"allow_log_search": True, "allow_sql": True},
        ))

        self.assertTrue(any(
            item.source == "Houyi" and item.content.get("reason_code") == "sql_template_not_applicable"
            for item in response.evidence
        ))

    async def test_external_api_timeout_marks_houyi_as_not_primary_path(self):
        houyi = SpyHouyiVerifier()
        runtime = self._runtime(log_search_node=NoHitLogNode(), houyi_verifier=houyi)

        response = await runtime.run(SupportDiagnosisRequest(
            message="最近半小时 ares-api generateRegisterNo 调顺丰接口超时",
            options={"allow_log_search": True, "allow_sql": True},
        ))

        self.assertFalse(houyi.called)
        self.assertTrue(any(
            item.source == "Houyi" and item.content.get("reason_code") == "sql_not_primary_path"
            for item in response.evidence
        ))
        actions = " ".join(response.next_actions)
        self.assertIn("traceId/requestId", actions)
        self.assertNotIn("patientId、orderId 或 visitId", actions)

    async def test_template_gap_can_fallback_to_controlled_text_to_sql(self):
        houyi = TextToSQLHouyiVerifier()
        runtime = self._runtime(log_search_node=NoHitLogNode(), houyi_verifier=houyi)

        response = await runtime.run(SupportDiagnosisRequest(
            message="刚才 traceId=abc123 Data too long for column clinical_situation",
            options={"allow_log_search": True, "allow_sql": True},
        ))

        self.assertTrue(houyi.called)
        reason_codes = [item.content.get("reason_code") for item in response.evidence if item.source == "Houyi"]
        self.assertIn("sql_schema_observed", reason_codes)
        self.assertIn("sql_template_not_applicable", reason_codes)

    async def test_stream_contains_started_steps_and_final(self):
        runtime = self._runtime(log_search_node=NoHitLogNode())

        events = await self._stream_events(runtime, SupportDiagnosisRequest(
            message="今天上午 ares-api 请求门诊流水号接口 generateRegisterNo 超时，提示 timeout threshold 10 sec",
            options={"allow_log_search": True, "allow_sql": True},
        ))

        self.assertEqual("started", events[0].event)
        self.assertTrue(any(item.event == "step" and item.step == "case_build" and item.status == "running" for item in events))
        self.assertTrue(any(item.event == "step" and item.step == "log_search" for item in events))
        self.assertEqual("final", events[-1].event)
        self.assertIn("case_id", events[-1].data)
        self.assertIn("diagnosis_level", events[-1].data)
        self.assertIn("report", events[-1].data)
        self.assertIn("conclusion", events[-1].data["report"])

    async def test_stream_gap_steps_do_not_stop_final(self):
        runtime = self._runtime(log_search_node=NoHitLogNode())

        events = await self._stream_events(runtime, SupportDiagnosisRequest(
            message="今天上午 ares-api 请求门诊流水号接口 generateRegisterNo 超时，提示 timeout threshold 10 sec",
            options={"allow_log_search": True, "allow_sql": True},
        ))

        log_done = [item for item in events if item.step == "log_search" and item.status in {"done", "failed", "skipped"}][-1]
        houyi_done = [item for item in events if item.step == "houyi_verify" and item.status in {"done", "failed", "skipped"}][-1]
        self.assertEqual("log_no_hits", log_done.data["reason_code"])
        self.assertEqual("sql_template_not_applicable", houyi_done.data["reason_code"])
        self.assertEqual("final", events[-1].event)
        synth_done = [item for item in events if item.step == "synthesize" and item.status == "done"][-1]
        self.assertIn("diagnosis_level", synth_done.data)

    async def test_stream_sparse_message_still_returns_final(self):
        runtime = self._runtime()

        events = await self._stream_events(runtime, SupportDiagnosisRequest(message="问题"))

        self.assertEqual("final", events[-1].event)
        self.assertEqual("need_more_info", events[-1].data["stage"])
        self.assertIn("report", events[-1].data)

    async def test_stream_runtime_exception_returns_error(self):
        class BrokenRuntime(DiagnosisRuntimeGraph):
            async def _case_build(self, state):
                raise RuntimeError("case builder exploded")

        runtime = BrokenRuntime(auto_ingest=False)

        events = await self._stream_events(runtime, SupportDiagnosisRequest(message="今天上午 timeout"))

        self.assertEqual("error", events[-1].event)
        self.assertIn("case builder exploded", events[-1].message)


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
                query_expander=StructuredQueryExpander(enabled=False),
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
