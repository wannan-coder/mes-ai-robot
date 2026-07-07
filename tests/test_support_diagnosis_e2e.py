from __future__ import annotations

import unittest

from models.support_diagnosis_models import Evidence, SupportDiagnosisRequest
from services.diagnosis_runtime_graph import DiagnosisRuntimeGraph
from services.query_expander import StructuredQueryExpander


class NoHistory:
    def retrieve(self, case):
        return []


class SimpleGraph:
    async def locate(self, case):
        return [Evidence(type="graph", source="Graphify", summary="located", content={"modules": [{"path": "Client.java"}]})]


class NoHitLog:
    async def collect(self, case, allow_log_search=False):
        return [Evidence(type="gap", source="LogSearch", summary="no hits", content={"reason_code": "log_no_hits"})]


class OrderIdLog:
    def __init__(self):
        self.calls = []

    async def collect(self, case, allow_log_search=False):
        self.calls.append(dict(case.entities))
        return [Evidence(
            type="log",
            source="LogSearch",
            summary="Found 1 diagnostic log hits",
            content={
                "reason_code": "log_success",
                "root_cause_confirmed": True,
                "hits": [{"trace_id": "trace-1", "message": "orderId=123456 generateRegisterNo Read timed out"}],
            },
        )]


class PatientAnchorHouyi:
    def __init__(self, candidate_count=1):
        self.candidate_count = candidate_count
        self.actions = []

    async def execute_text_to_sql(self, case, allow_sql=False):
        return [Evidence(type="gap", source="Houyi", summary="no template", content={"reason_code": "sql_template_not_applicable"})]

    async def resolve_anchor(self, case, allow_sql=False):
        self.actions.append("resolve_anchor")
        rows = [{"id": index + 1, "name": case.entities.get("patient_name", "王小波")} for index in range(self.candidate_count)]
        return [Evidence(
            type="sql",
            source="Houyi",
            summary="candidate patients",
            content={"reason_code": "sql_success", "template": "patients_by_name", "diagnostic_scope": "candidate_resolution", "root_cause_confirmed": False, "data": rows, "row_count": len(rows)},
            confidence=0.4,
        )]

    async def observe_business(self, case, allow_sql=False):
        self.actions.append("observe_business")
        return [Evidence(
            type="sql",
            source="Houyi",
            summary="recent orders",
            content={"reason_code": "sql_success", "template": "orders_by_patient_id_recent", "diagnostic_scope": "business_observation", "root_cause_confirmed": False, "data": [{"id": 123456, "patients_id": case.entities.get("patient_id"), "visit_id": 9}]},
        )]


class ObservingHouyi:
    def __init__(self):
        self.observed = False

    async def execute_text_to_sql(self, case, allow_sql=False):
        return [Evidence(type="gap", source="Houyi", summary="not applicable", content={"reason_code": "sql_template_not_applicable"})]

    async def observe_business(self, case, allow_sql=False):
        self.observed = True
        return [Evidence(
            type="sql",
            source="Houyi",
            summary="order observed",
            content={"reason_code": "sql_success", "template": "order_status_by_order_id", "diagnostic_scope": "business_observation", "root_cause_confirmed": False, "data": [{"id": case.entities.get("order_id"), "order_status": "FAILED"}]},
        )]

    async def execute_template(self, template_name, params, allow_sql=False):
        self.observed = True
        return [Evidence(
            type="sql",
            source="Houyi",
            summary="template observed",
            content={"reason_code": "sql_success", "template": template_name, "diagnostic_scope": "business_observation", "root_cause_confirmed": False, "data": [{"id": params.get("order_id")}]},
        )][0]


class SupportDiagnosisE2ETest(unittest.IsolatedAsyncioTestCase):
    def _runtime(self, log_node=None, houyi=None):
        return DiagnosisRuntimeGraph(
            historical_retriever=NoHistory(),
            graphrag_locator=SimpleGraph(),
            log_search_node=log_node or NoHitLog(),
            houyi_verifier=houyi or PatientAnchorHouyi(),
            query_expander=StructuredQueryExpander(enabled=False),
            auto_ingest=False,
        )

    async def test_patient_name_resolves_candidate_then_observes_business(self):
        houyi = PatientAnchorHouyi(candidate_count=1)
        response = await self._runtime(houyi=houyi).run(SupportDiagnosisRequest(
            message="患者王小波今天上午提交订单失败",
            options={"allow_sql": True, "allow_log_search": True},
        ))

        self.assertIn("resolve_anchor", houyi.actions)
        self.assertIn("observe_business", houyi.actions)
        self.assertTrue(any(item.content.get("diagnostic_scope") == "candidate_resolution" for item in response.evidence))
        self.assertTrue(any(item.content.get("diagnostic_scope") == "business_observation" for item in response.evidence))

    async def test_multiple_patient_candidates_require_confirmation(self):
        houyi = PatientAnchorHouyi(candidate_count=2)
        response = await self._runtime(houyi=houyi).run(SupportDiagnosisRequest(
            message="患者王小波今天上午提交订单失败",
            options={"allow_sql": True, "allow_log_search": True},
        ))

        self.assertIn("confirm_business_anchor", response.missing_slots)
        self.assertNotIn("observe_business", houyi.actions)
        self.assertNotEqual("verified", response.diagnosis_level)

    async def test_log_order_id_triggers_houyi_observation(self):
        houyi = ObservingHouyi()
        response = await self._runtime(log_node=OrderIdLog(), houyi=houyi).run(SupportDiagnosisRequest(
            message="最近半小时 ares-api generateRegisterNo 调顺丰接口超时",
            options={"allow_sql": True, "allow_log_search": True},
        ))

        self.assertTrue(houyi.observed)
        self.assertTrue(any(item.type == "log" for item in response.evidence))
        self.assertTrue(any(item.source == "Houyi" and item.content.get("diagnostic_scope") == "business_observation" for item in response.evidence))
        self.assertIsNotNone(response.report)
        self.assertNotIn("Found 1 diagnostic log hits", response.report.conclusion)
        self.assertTrue(response.report.verified_evidence)
        self.assertTrue(response.report.code_candidates)
        report_text = " ".join(response.report.verification_steps + response.report.long_term_fixes)
        self.assertIn("HTTP client", report_text)

    async def test_order_id_can_observe_business_directly(self):
        houyi = ObservingHouyi()
        response = await self._runtime(houyi=houyi).run(SupportDiagnosisRequest(
            message="今天上午 orderId=123456 保存失败 clinical_situation too long",
            options={"allow_sql": True, "allow_log_search": True},
        ))

        self.assertTrue(houyi.observed)
        self.assertTrue(any(item.source == "Houyi" for item in response.evidence))
        self.assertIsNotNone(response.report)
        report_text = " ".join(response.report.immediate_actions + response.report.verification_steps + response.report.long_term_fixes)
        self.assertIn("缩短 clinicalSituation", report_text)
        self.assertIn("字段扩容", report_text)


if __name__ == "__main__":
    unittest.main()
