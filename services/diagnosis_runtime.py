from __future__ import annotations

from models.support_diagnosis_models import DiagnosisResponse, InvestigationCase, SupportDiagnosisRequest
from services.case_builder import CaseBuilder
from services.diagnosis_runtime_graph import DiagnosisRuntimeGraph
from services.diagnosis_synthesizer import DiagnosisSynthesizer
from services.historical_case_service import HistoricalCaseRetriever
from services.query_expander import StructuredQueryExpander
from tools.graphrag_locator import GraphRAGLocator
from tools.houyi_query_templates import HouyiSQLVerifier, resolve_houyi_field
from tools.log_search import LogSearchNode


class DiagnosisRuntime:
    def __init__(
        self,
        case_builder: CaseBuilder | None = None,
        historical_retriever: HistoricalCaseRetriever | None = None,
        graphrag_locator: GraphRAGLocator | None = None,
        log_search_node: LogSearchNode | None = None,
        houyi_verifier: HouyiSQLVerifier | None = None,
        synthesizer: DiagnosisSynthesizer | None = None,
        query_expander: StructuredQueryExpander | None = None,
    ) -> None:
        self.case_builder = case_builder or CaseBuilder()
        self.historical_retriever = historical_retriever
        self.graphrag_locator = graphrag_locator
        self.log_search_node = log_search_node
        self.houyi_verifier = houyi_verifier
        self.synthesizer = synthesizer or DiagnosisSynthesizer()
        self.query_expander = query_expander

    async def run(self, request: SupportDiagnosisRequest) -> DiagnosisResponse:
        runtime_graph = DiagnosisRuntimeGraph(
            case_builder=self.case_builder,
            historical_retriever=self.historical_retriever,
            graphrag_locator=self.graphrag_locator,
            log_search_node=self.log_search_node,
            houyi_verifier=self.houyi_verifier,
            synthesizer=self.synthesizer,
            query_expander=self.query_expander,
        )
        return await runtime_graph.run(request)

    def _houyi_template(self, case: InvestigationCase) -> tuple[str, dict] | tuple[None, dict]:
        if case.entities.get("problem_family") == "external_api_timeout" and not any(case.entities.get(key) for key in ("patient_id", "order_id", "visit_id")):
            return None, {"reason_code": "sql_not_primary_path", "problem_family": "external_api_timeout"}
        if case.entities.get("field") and case.entities.get("visit_id"):
            resolved = resolve_houyi_field(case.entities["field"])
            if not resolved:
                return None, {"reason_code": "sql_template_missing", "field": case.entities["field"]}
            return "visit_field_length_by_visit_id", {"field": resolved[1], "visit_id": case.entities["visit_id"]}
        if case.entities.get("field") and case.entities.get("patient_id"):
            resolved = resolve_houyi_field(case.entities["field"])
            if not resolved:
                return None, {"reason_code": "sql_template_missing", "field": case.entities["field"]}
            return "visit_field_length_by_patient_id", {"field": resolved[1], "patient_id": case.entities["patient_id"]}
        if case.entities.get("field") and case.entities.get("order_id"):
            resolved = resolve_houyi_field(case.entities["field"])
            if not resolved:
                return None, {"reason_code": "sql_template_missing", "field": case.entities["field"]}
            return "visit_field_length_by_order_id", {"field": resolved[1], "order_id": case.entities["order_id"]}
        if case.entities.get("patient_id"):
            return "recent_visits_by_patient_id", {"patient_id": case.entities["patient_id"]}
        if case.entities.get("order_id"):
            return "order_status_by_order_id", {"order_id": case.entities["order_id"]}
        return None, {"reason_code": "sql_template_not_applicable"}
