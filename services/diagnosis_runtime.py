from __future__ import annotations

from models.support_diagnosis_models import DiagnosisResponse, InvestigationCase, SupportDiagnosisRequest
from services.case_builder import CaseBuilder
from services.evidence_store import EvidenceStore
from services.historical_case_service import HistoricalCaseRetriever
from services.diagnosis_synthesizer import DiagnosisSynthesizer
from tools.graphrag_locator import GraphRAGLocator
from tools.houyi_query_templates import HouyiSQLVerifier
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
    ) -> None:
        self.case_builder = case_builder or CaseBuilder()
        self.historical_retriever = historical_retriever or HistoricalCaseRetriever()
        self.graphrag_locator = graphrag_locator or GraphRAGLocator()
        self.log_search_node = log_search_node or LogSearchNode()
        self.houyi_verifier = houyi_verifier or HouyiSQLVerifier()
        self.synthesizer = synthesizer or DiagnosisSynthesizer()

    async def run(self, request: SupportDiagnosisRequest) -> DiagnosisResponse:
        case = self.case_builder.build(request)
        store = EvidenceStore()

        if len(case.missing_slots) >= 3:
            case.evidence = store.all()
            return self.synthesizer.synthesize(case)

        store.extend(self.historical_retriever.retrieve(case))
        store.extend(await self.graphrag_locator.locate(case))
        store.extend(await self.log_search_node.collect(case, request.options.allow_log_search))

        template_name, params = self._houyi_template(case)
        if template_name:
            store.add(await self.houyi_verifier.execute_template(template_name, params, request.options.allow_sql))
        elif request.options.allow_sql:
            store.add_gap("Houyi", "No matching Houyi template for extracted entities")

        case.evidence = store.all()
        case.stage = "evidence_collected"
        return self.synthesizer.synthesize(case)

    def _houyi_template(self, case: InvestigationCase) -> tuple[str, dict] | tuple[None, dict]:
        if case.entities.get("patient_id"):
            return "visit_by_patient_id", {"patient_id": case.entities["patient_id"]}
        if case.entities.get("field") and case.entities.get("visit_id"):
            return "field_length_check", {
                "table": "ace_patients_visit",
                "field": case.entities["field"],
                "id_field": "id",
                "id_value": case.entities["visit_id"],
            }
        return None, {}
