from __future__ import annotations

import os
from typing import Any

try:
    from langgraph.graph import END, START, StateGraph
except ModuleNotFoundError:  # Local test environments may install requirements later.
    END = "__end__"
    START = "__start__"
    StateGraph = None

from models.support_diagnosis_models import DiagnosisResponse, Evidence, InvestigationCase, SupportDiagnosisRequest
from services.case_builder import CaseBuilder
from services.diagnosis_state import DiagnosisState
from services.diagnosis_store import DiagnosisStore
from services.diagnosis_synthesizer import DiagnosisSynthesizer
from services.evidence_bundle import EvidenceBundleBuilder
from services.evidence_store import EvidenceStore
from services.historical_case_service import HistoricalCaseRetriever
from services.knowledge_ingest import KnowledgeIngestor
from services.knowledge_store import KnowledgeStore
from services.llm_summarizer import EvidenceLlmSummarizer
from tools.graphrag_locator import GraphRAGLocator
from tools.houyi_query_templates import HouyiSQLVerifier, resolve_houyi_field
from tools.log_search import LogSearchNode


class DiagnosisRuntimeGraph:
    """LangGraph state machine for support diagnosis."""

    def __init__(
        self,
        case_builder: CaseBuilder | None = None,
        historical_retriever: HistoricalCaseRetriever | None = None,
        graphrag_locator: GraphRAGLocator | None = None,
        log_search_node: LogSearchNode | None = None,
        houyi_verifier: HouyiSQLVerifier | None = None,
        synthesizer: DiagnosisSynthesizer | None = None,
        diagnosis_store: DiagnosisStore | None = None,
        knowledge_store: KnowledgeStore | None = None,
        auto_ingest: bool = True,
    ) -> None:
        self.case_builder = case_builder or CaseBuilder()
        self.knowledge_store = knowledge_store or KnowledgeStore()
        if auto_ingest:
            self._ingest_default_knowledge()
        self.historical_retriever = historical_retriever or HistoricalCaseRetriever(knowledge_store=self.knowledge_store)
        self.graphrag_locator = graphrag_locator or GraphRAGLocator()
        self.log_search_node = log_search_node or LogSearchNode()
        self.houyi_verifier = houyi_verifier or HouyiSQLVerifier()
        self.synthesizer = synthesizer or DiagnosisSynthesizer()
        self.llm_summarizer = EvidenceLlmSummarizer()
        self.diagnosis_store = diagnosis_store or DiagnosisStore()
        self._graph = self._build_graph()
        self.backend = "langgraph" if StateGraph is not None else "sequential"

    async def run(self, request: SupportDiagnosisRequest) -> DiagnosisResponse:
        state: DiagnosisState = {
            "request": request,
            "case": None,
            "memory_context": {},
            "memory_evidence": [],
            "knowledge_evidence": [],
            "graph_evidence": [],
            "log_evidence": [],
            "sql_evidence": [],
            "gaps": [],
            "final_response": None,
        }
        result = await self._graph.ainvoke(state)
        response = result.get("final_response")
        if response is None:
            case = result.get("case") or self.case_builder.build(request)
            response = self.synthesizer.synthesize(case)
        return response

    def _build_graph(self):
        if StateGraph is None:
            return _SequentialDiagnosisGraph(self)
        builder = StateGraph(DiagnosisState)
        builder.add_node("case_build", self._case_build)
        builder.add_node("memory_load", self._memory_load)
        builder.add_node("knowledge_retrieve", self._knowledge_retrieve)
        builder.add_node("graphify_locate", self._graphify_locate)
        builder.add_node("log_search", self._log_search)
        builder.add_node("houyi_verify", self._houyi_verify)
        builder.add_node("synthesize", self._synthesize)
        builder.add_node("evidence_persist", self._evidence_persist)
        builder.add_edge(START, "case_build")
        builder.add_conditional_edges("case_build", self._route_after_case_build, {"need_more_info": "synthesize", "continue": "memory_load"})
        builder.add_edge("memory_load", "knowledge_retrieve")
        builder.add_edge("knowledge_retrieve", "graphify_locate")
        builder.add_edge("graphify_locate", "log_search")
        builder.add_edge("log_search", "houyi_verify")
        builder.add_edge("houyi_verify", "synthesize")
        builder.add_edge("synthesize", "evidence_persist")
        builder.add_edge("evidence_persist", END)
        return builder.compile()

    async def _case_build(self, state: DiagnosisState) -> DiagnosisState:
        case = self.case_builder.build(state["request"])
        return {"case": case}

    async def _memory_load(self, state: DiagnosisState) -> DiagnosisState:
        case = self._case(state)
        try:
            recent_cases = self.diagnosis_store.find_recent_cases(limit=5)
            similar_cases = self.diagnosis_store.search_similar_cases(case.user_input, case.entities, limit=5)
            return {
                "memory_context": {"recent_cases": recent_cases, "similar_cases": similar_cases},
                "memory_evidence": [self._similar_case_evidence(item) for item in similar_cases],
            }
        except Exception as exc:
            return {
                "memory_context": {},
                "memory_evidence": [],
                "gaps": [*state.get("gaps", []), self._gap("Memory", "Diagnosis memory unavailable", exc)],
            }

    async def _knowledge_retrieve(self, state: DiagnosisState) -> DiagnosisState:
        case = self._case(state)
        try:
            return {"knowledge_evidence": self.historical_retriever.retrieve(case)}
        except Exception as exc:
            return {"knowledge_evidence": [], "gaps": [*state.get("gaps", []), self._gap("KnowledgeStore", "Knowledge store unavailable", exc)]}

    async def _graphify_locate(self, state: DiagnosisState) -> DiagnosisState:
        case = self._case(state)
        return {"graph_evidence": await self.graphrag_locator.locate(case)}

    async def _log_search(self, state: DiagnosisState) -> DiagnosisState:
        case = self._case(state)
        request = state["request"]
        return {"log_evidence": await self.log_search_node.collect(case, self._effective_allow(request.options.allow_log_search, "LOG_SEARCH_AUTO_ENABLED"))}

    async def _houyi_verify(self, state: DiagnosisState) -> DiagnosisState:
        case = self._case(state)
        request = state["request"]
        template_name, params = self._houyi_template(case)
        if not template_name:
            if self._effective_allow(request.options.allow_sql, "HOUYI_AUTO_ENABLED"):
                reason_code = str(params.get("reason_code") or "sql_template_not_applicable")
                return {"sql_evidence": [Evidence(type="gap", source="Houyi", summary="No matching Houyi template for extracted entities", content={"reason_code": reason_code, **params}, confidence=0.0)]}
            return {"sql_evidence": []}
        if not self._effective_allow(request.options.allow_sql, "HOUYI_AUTO_ENABLED"):
            return {"sql_evidence": [Evidence(type="gap", source="Houyi", summary="Houyi SQL execution disabled", content={"template": template_name}, confidence=0.0)]}
        return {"sql_evidence": [await self.houyi_verifier.execute_template(template_name, params, allow_sql=True)]}

    async def _synthesize(self, state: DiagnosisState) -> DiagnosisState:
        case = self._case(state)
        store = EvidenceStore()
        store.extend(state.get("memory_evidence", []))
        store.extend(state.get("knowledge_evidence", []))
        store.extend(state.get("graph_evidence", []))
        store.extend(state.get("log_evidence", []))
        store.extend(state.get("sql_evidence", []))
        store.extend(state.get("gaps", []))
        case.evidence = store.all()
        if case.stage != "need_more_info":
            case.stage = "evidence_collected"
        response = self.synthesizer.synthesize(case)
        try:
            if self.llm_summarizer.configured:
                bundle = EvidenceBundleBuilder().build(case)
                llm_summary = await self.llm_summarizer.summarize_bundle(bundle)
                if llm_summary:
                    response.summary = llm_summary
        except Exception as exc:
            case.evidence.append(self._gap("LLM", "LLM summary unavailable", exc))
            response.evidence = case.evidence
        return {"case": case, "final_response": response}

    async def _evidence_persist(self, state: DiagnosisState) -> DiagnosisState:
        case = self._case(state)
        response = state.get("final_response")
        try:
            self.diagnosis_store.save_case(case, response)
            self.diagnosis_store.save_evidence(case.case_id, case.evidence)
            return {}
        except Exception as exc:
            if response is not None:
                response.evidence.append(self._gap("DiagnosisStore", "Evidence persist failed", exc))
            return {"final_response": response}

    def _route_after_case_build(self, state: DiagnosisState) -> str:
        case = self._case(state)
        return "need_more_info" if len(case.missing_slots) >= 3 else "continue"

    def _effective_allow(self, request_value: bool, env_name: str) -> bool:
        if request_value:
            return True
        return os.getenv(env_name, "false").lower() in {"1", "true", "yes", "on"}

    def _houyi_template(self, case: InvestigationCase) -> tuple[str | None, dict[str, Any]]:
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
        if case.entities.get("patient_id"):
            return "recent_visits_by_patient_id", {"patient_id": case.entities["patient_id"]}
        if case.entities.get("order_id"):
            return "order_status_by_order_id", {"order_id": case.entities["order_id"]}
        return None, {"reason_code": "sql_template_not_applicable"}

    def _case(self, state: DiagnosisState) -> InvestigationCase:
        case = state.get("case")
        if case is None:
            raise RuntimeError("Diagnosis case has not been built")
        return case

    def _gap(self, source: str, summary: str, exc: Exception) -> Evidence:
        return Evidence(type="gap", source=source, summary=summary, content={"error": str(exc)}, confidence=0.0)

    def _similar_case_evidence(self, item: dict[str, Any]) -> Evidence:
        supports = [str(value) for value in item.get("matched_fields", []) if value]
        case_id = item.get("case_id")
        return Evidence(
            type="historical_case",
            source="DiagnosisMemory",
            summary=f"Similar historical diagnosis case found: {case_id}" if case_id else "Similar historical diagnosis case found",
            content={
                "historical_only": True,
                "case_id": case_id,
                "score": item.get("score"),
                "updated_at": item.get("updated_at"),
                "matched_reason": item.get("matched_fields", []),
                "root_cause_pattern": item.get("summary") or "",
            },
            supports=supports,
            confidence=min(0.85, max(0.45, float(item.get("score", 1)) / 10.0)),
        )

    def _ingest_default_knowledge(self) -> None:
        try:
            KnowledgeIngestor(self.knowledge_store).ingest_historical_cases()
        except Exception:
            pass


class _SequentialDiagnosisGraph:
    def __init__(self, runtime: DiagnosisRuntimeGraph) -> None:
        self.runtime = runtime

    async def ainvoke(self, state: DiagnosisState) -> DiagnosisState:
        state.update(await self.runtime._case_build(state))
        if self.runtime._route_after_case_build(state) == "need_more_info":
            state.update(await self.runtime._synthesize(state))
            state.update(await self.runtime._evidence_persist(state))
            return state
        for node in (
            self.runtime._memory_load,
            self.runtime._knowledge_retrieve,
            self.runtime._graphify_locate,
            self.runtime._log_search,
            self.runtime._houyi_verify,
            self.runtime._synthesize,
            self.runtime._evidence_persist,
        ):
            state.update(await node(state))
        return state

