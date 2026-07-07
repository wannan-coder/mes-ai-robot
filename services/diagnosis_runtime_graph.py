from __future__ import annotations

import os
from typing import Any, AsyncIterator, Awaitable, Callable

try:
    from langgraph.graph import END, START, StateGraph
except ModuleNotFoundError:  # Local test environments may install requirements later.
    END = "__end__"
    START = "__start__"
    StateGraph = None

from models.support_diagnosis_models import DiagnosisResponse, DiagnosisStreamEvent, Evidence, InvestigationCase, SupportDiagnosisRequest
from services.anchor_resolver import AnchorResolver
from services.case_builder import CaseBuilder
from services.case_enricher import CaseEnricher
from services.diagnosis_report_builder import DiagnosisReportBuilder
from services.diagnosis_state import DiagnosisState
from services.diagnosis_store import DiagnosisStore
from services.diagnosis_synthesizer import DiagnosisSynthesizer
from services.evidence_planner import EvidencePlanner, InvestigationAction
from services.evidence_bundle import EvidenceBundleBuilder
from services.evidence_store import EvidenceStore
from services.historical_case_service import HistoricalCaseRetriever
from services.knowledge_ingest import KnowledgeIngestor
from services.knowledge_store import KnowledgeStore
from services.llm_summarizer import EvidenceLlmSummarizer
from services.query_expander import StructuredQueryExpander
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
        query_expander: StructuredQueryExpander | None = None,
        anchor_resolver: AnchorResolver | None = None,
        case_enricher: CaseEnricher | None = None,
        evidence_planner: EvidencePlanner | None = None,
        auto_ingest: bool = True,
    ) -> None:
        self.case_builder = case_builder or CaseBuilder()
        self.query_expander = query_expander or StructuredQueryExpander()
        self.knowledge_store = knowledge_store or KnowledgeStore()
        if auto_ingest:
            self._ingest_default_knowledge()
        self.historical_retriever = historical_retriever or HistoricalCaseRetriever(knowledge_store=self.knowledge_store)
        self.graphrag_locator = graphrag_locator or GraphRAGLocator()
        self.log_search_node = log_search_node or LogSearchNode()
        self.houyi_verifier = houyi_verifier or HouyiSQLVerifier()
        self.synthesizer = synthesizer or DiagnosisSynthesizer()
        self.anchor_resolver = anchor_resolver or AnchorResolver()
        self.case_enricher = case_enricher or CaseEnricher(self.anchor_resolver)
        self.evidence_planner = evidence_planner or EvidencePlanner(self.anchor_resolver)
        self.evidence_loop_enabled = os.getenv("SUPPORT_DIAGNOSIS_EVIDENCE_LOOP_ENABLED", "true").lower() in {"1", "true", "yes", "on"}
        self.max_investigation_rounds = max(0, int(os.getenv("SUPPORT_DIAGNOSIS_MAX_INVESTIGATION_ROUNDS", "2")))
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
            "loop_history": [],
            "final_response": None,
        }
        result = await self._graph.ainvoke(state)
        response = result.get("final_response")
        if response is None:
            case = result.get("case") or self.case_builder.build(request)
            response = self.synthesizer.synthesize(case)
        return response

    async def run_stream(self, request: SupportDiagnosisRequest) -> AsyncIterator[DiagnosisStreamEvent]:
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
            "loop_history": [],
            "final_response": None,
        }
        yield DiagnosisStreamEvent(event="started", title="开始诊断", status="running", message="正在初始化诊断链路")
        try:
            async for event in self._run_stream_steps(state):
                yield event
        except Exception as exc:
            yield DiagnosisStreamEvent(event="error", title="诊断失败", status="failed", message=str(exc))

    async def _run_stream_steps(self, state: DiagnosisState) -> AsyncIterator[DiagnosisStreamEvent]:
        async for event in self._stream_node_events("case_build", "线索抽取", self._case_build, state):
            yield event
        if self._route_after_case_build(state) == "need_more_info":
            async for event in self._stream_node_events("synthesize", "诊断结论生成", self._synthesize, state):
                yield event
            async for event in self._stream_node_events("evidence_persist", "证据保存", self._evidence_persist, state):
                yield event
            response = state.get("final_response")
            if response is None:
                raise RuntimeError("stream finished without final response")
            yield DiagnosisStreamEvent(event="final", title="诊断完成", status="done", message="诊断完成", data=response.model_dump())
            return

        for step, title, node in (
            ("memory_load", "历史案例检索", self._memory_load),
            ("knowledge_retrieve", "知识库检索", self._knowledge_retrieve),
            ("graphify_locate", "代码图谱定位", self._graphify_locate),
            ("log_search", "日志检索", self._log_search),
            ("houyi_verify", "Houyi 数据验证", self._houyi_verify),
            ("evidence_loop", "多轮证据规划", self._evidence_loop),
            ("synthesize", "诊断结论生成", self._synthesize),
            ("evidence_persist", "证据保存", self._evidence_persist),
        ):
            async for event in self._stream_node_events(step, title, node, state):
                yield event
        response = state.get("final_response")
        if response is None:
            case = state.get("case") or self.case_builder.build(state["request"])
            response = self.synthesizer.synthesize(case)
        yield DiagnosisStreamEvent(event="final", title="诊断完成", status="done", message="诊断完成", data=response.model_dump())

    async def _stream_node_events(
        self,
        step: str,
        title: str,
        node: Callable[[DiagnosisState], Awaitable[DiagnosisState]],
        state: DiagnosisState,
    ) -> AsyncIterator[DiagnosisStreamEvent]:
        yield DiagnosisStreamEvent(event="step", step=step, title=title, status="running", message=f"正在{title}")
        try:
            update = await node(state)
            state.update(update)
            yield self._step_done(step, title, state)
        except Exception as exc:
            yield DiagnosisStreamEvent(event="step", step=step, title=title, status="failed", message=f"{title}失败：{exc}")
            if step == "case_build":
                raise

    def _step_done(self, step: str, title: str, state: DiagnosisState) -> DiagnosisStreamEvent:
        status = "done"
        message = f"{title}完成"
        data: dict[str, Any] = {}
        if step == "case_build":
            case = self._case(state)
            entities = case.entities
            clues = []
            for key in ("service", "api_name", "trace_id", "request_id", "patient_id", "order_id", "visit_id", "field", "error_type"):
                if entities.get(key):
                    clues.append(f"{key}={entities[key]}")
            message = "线索抽取完成" + (f"：{', '.join(clues[:5])}" if clues else "")
            data = {"entities": entities, "missing_slots": case.missing_slots}
        elif step == "memory_load":
            count = len(state.get("memory_evidence", []))
            message = f"历史案例检索完成：找到 {count} 条相似记录" if count else "历史案例检索完成：未找到高可信相似记录"
            data = {"count": count}
        elif step == "knowledge_retrieve":
            count = len(state.get("knowledge_evidence", []))
            message = f"知识库检索完成：命中 {count} 条参考" if count else "知识库检索完成：未命中参考"
            data = {"count": count}
        elif step == "graphify_locate":
            evidence = state.get("graph_evidence", [])
            gaps = [item for item in evidence if item.type == "gap"]
            if gaps:
                status = "failed"
                message = gaps[0].summary
            else:
                count = sum(len(item.content.get("modules", [])) for item in evidence)
                message = f"Graphify 已定位 {count} 个候选模块" if count else "Graphify 已完成代码图谱定位"
            data = self._event_data_from_evidence(evidence)
        elif step == "log_search":
            status, message, data = self._tool_step_result(state.get("log_evidence", []), "日志已命中", "日志检索完成")
        elif step == "houyi_verify":
            status, message, data = self._tool_step_result(state.get("sql_evidence", []), "Houyi 已执行只读模板", "Houyi 数据验证完成")
        elif step == "evidence_loop":
            history = state.get("loop_history", [])
            count = len(history)
            message = f"多轮证据规划完成：执行 {count} 个补充动作" if count else "多轮证据规划完成：暂无补充动作"
            data = {"count": count, "actions": [item.get("tool") for item in history if isinstance(item, dict)]}
        elif step == "synthesize":
            response = state.get("final_response")
            message = "诊断结论生成完成"
            data = {
                "case_id": response.case_id,
                "confidence": response.confidence,
                "diagnosis_level": response.diagnosis_level,
                "evidence_grade": response.evidence_grade,
            } if response else {}
        elif step == "evidence_persist":
            message = "证据保存完成"
        return DiagnosisStreamEvent(event="step", step=step, title=title, status=status, message=message, data=data)

    def _tool_step_result(self, evidence: list[Evidence], success_message: str, default_message: str) -> tuple[str, str, dict[str, Any]]:
        if any(item.type != "gap" for item in evidence):
            return "done", success_message, self._event_data_from_evidence(evidence)
        reason_code = ""
        summary = default_message
        if evidence:
            item = evidence[0]
            reason_code = str(item.content.get("reason_code") or "")
            summary = self._message_for_reason(item.source, reason_code) or item.summary or default_message
        status = "skipped" if reason_code in {"sql_template_not_applicable", "sql_disabled", "log_disabled", "log_query_too_broad"} else "failed" if reason_code.endswith("_failed") or reason_code in {"log_profile_missing", "sql_auth_failed", "sql_template_missing"} else "done"
        return status, summary, self._event_data_from_evidence(evidence)

    def _event_data_from_evidence(self, evidence: list[Evidence]) -> dict[str, Any]:
        if not evidence:
            return {"count": 0}
        reason_codes = [item.content.get("reason_code") for item in evidence if item.content.get("reason_code")]
        return {
            "count": len(evidence),
            "types": [item.type for item in evidence],
            "reason_codes": reason_codes,
            "reason_code": reason_codes[0] if reason_codes else "",
        }

    def _message_for_reason(self, source: str, reason_code: str) -> str:
        messages = {
            "log_success": "日志已命中",
            "log_no_hits": "日志已检索但未命中",
            "log_query_failed": "日志查询失败",
            "log_query_too_broad": "日志查询条件过宽，已跳过",
            "log_profile_missing": "日志配置或 profile 不完整",
            "log_disabled": "日志检索未启用",
            "sql_success": "Houyi 已执行只读模板",
            "sql_no_rows": "Houyi 模板查无记录",
            "sql_schema_observed": "Houyi 已读取表结构",
            "sql_text_to_sql_success": "Houyi 已执行受控 SQL",
            "sql_text_to_sql_unavailable": "Houyi 受控 SQL 生成不可用",
            "sql_text_to_sql_failed": "Houyi 受控 SQL 生成失败",
            "sql_template_not_applicable": "当前线索不适用 Houyi 模板",
            "sql_template_missing": "未匹配到安全 SQL 模板",
            "sql_not_primary_path": "Houyi 暂未形成数据库验证证据",
            "sql_auth_failed": "Houyi 登录态失效",
            "sql_query_failed": "Houyi 查询失败",
            "sql_disabled": "Houyi 未启用",
            "sql_anchor_resolution_disabled": "Houyi 锚点解析未启用",
        }
        return messages.get(reason_code, "")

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
        builder.add_node("evidence_loop", self._evidence_loop)
        builder.add_node("synthesize", self._synthesize)
        builder.add_node("evidence_persist", self._evidence_persist)
        builder.add_edge(START, "case_build")
        builder.add_conditional_edges("case_build", self._route_after_case_build, {"need_more_info": "synthesize", "continue": "memory_load"})
        builder.add_edge("memory_load", "knowledge_retrieve")
        builder.add_edge("knowledge_retrieve", "graphify_locate")
        builder.add_edge("graphify_locate", "log_search")
        builder.add_edge("log_search", "houyi_verify")
        builder.add_edge("houyi_verify", "evidence_loop")
        builder.add_edge("evidence_loop", "synthesize")
        builder.add_edge("synthesize", "evidence_persist")
        builder.add_edge("evidence_persist", END)
        return builder.compile()

    async def _case_build(self, state: DiagnosisState) -> DiagnosisState:
        case = self.case_builder.build(state["request"])
        try:
            case = await self.query_expander.expand_case(case)
        except Exception as exc:
            if case.clues:
                case.clues.warnings.append(f"llm_query_expansion_unavailable: {exc}")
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
                if reason_code != "sql_not_primary_path" and hasattr(self.houyi_verifier, "execute_text_to_sql"):
                    result = await self.houyi_verifier.execute_text_to_sql(case, allow_sql=True)
                    return {"sql_evidence": result if isinstance(result, list) else [result]}
                return {"sql_evidence": [Evidence(type="gap", source="Houyi", summary="No matching Houyi template for extracted entities", content={"reason_code": reason_code, **params}, confidence=0.0)]}
            return {"sql_evidence": []}
        if not self._effective_allow(request.options.allow_sql, "HOUYI_AUTO_ENABLED"):
            return {"sql_evidence": [Evidence(type="gap", source="Houyi", summary="Houyi SQL execution disabled", content={"template": template_name}, confidence=0.0)]}
        return {"sql_evidence": [await self.houyi_verifier.execute_template(template_name, params, allow_sql=True)]}

    async def _evidence_loop(self, state: DiagnosisState) -> DiagnosisState:
        if not self.evidence_loop_enabled or self.max_investigation_rounds <= 0:
            return {"loop_history": []}
        case = self._case(state)
        request = state["request"]
        history: list[InvestigationAction] = []
        self.case_enricher.enrich(case, self._all_evidence(state))
        for _ in range(self.max_investigation_rounds):
            action = self.evidence_planner.plan_next(case, self._all_evidence(state), history)
            if action.tool == "stop":
                break
            evidence_items = await self._execute_investigation_action(action, state, request)
            history.append(action)
            if not evidence_items:
                break
            self._append_loop_evidence(state, action, evidence_items)
            added = self.case_enricher.enrich(case, evidence_items)
            if action.tool != "houyi_anchor" and not added:
                break
        return {
            "case": case,
            "graph_evidence": state.get("graph_evidence", []),
            "log_evidence": state.get("log_evidence", []),
            "sql_evidence": state.get("sql_evidence", []),
            "gaps": state.get("gaps", []),
            "loop_history": [item.__dict__ for item in history],
        }

    async def _execute_investigation_action(self, action: InvestigationAction, state: DiagnosisState, request: SupportDiagnosisRequest) -> list[Evidence]:
        case = self._case(state)
        allow_sql = self._effective_allow(request.options.allow_sql, "HOUYI_AUTO_ENABLED")
        allow_log_search = self._effective_allow(request.options.allow_log_search, "LOG_SEARCH_AUTO_ENABLED")
        if action.tool in {"houyi_anchor", "houyi_observe"} and not allow_sql:
            return []
        if action.tool == "houyi_anchor" and hasattr(self.houyi_verifier, "resolve_anchor"):
            return await self.houyi_verifier.resolve_anchor(case, allow_sql=allow_sql)
        if action.tool == "houyi_observe":
            if hasattr(self.houyi_verifier, "observe_business"):
                return await self.houyi_verifier.observe_business(case, allow_sql=allow_sql)
            template_name, params = self._houyi_template(case)
            if template_name and hasattr(self.houyi_verifier, "execute_template"):
                return [await self.houyi_verifier.execute_template(template_name, params, allow_sql=allow_sql)]
        if action.tool == "log_search":
            if not allow_log_search:
                return []
            return await self.log_search_node.collect(case, allow_log_search)
        if action.tool == "graphify":
            return await self.graphrag_locator.locate(case)
        return []

    def _append_loop_evidence(self, state: DiagnosisState, action: InvestigationAction, evidence_items: list[Evidence]) -> None:
        if action.tool in {"houyi_anchor", "houyi_observe"}:
            state.setdefault("sql_evidence", []).extend(evidence_items)
        elif action.tool == "log_search":
            state.setdefault("log_evidence", []).extend(evidence_items)
        elif action.tool == "graphify":
            state.setdefault("graph_evidence", []).extend(evidence_items)
        else:
            state.setdefault("gaps", []).extend(evidence_items)

    def _all_evidence(self, state: DiagnosisState) -> list[Evidence]:
        evidence: list[Evidence] = []
        for key in ("memory_evidence", "knowledge_evidence", "graph_evidence", "log_evidence", "sql_evidence", "gaps"):
            evidence.extend(state.get(key, []))
        return evidence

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
                    response.report = DiagnosisReportBuilder().build(response)
        except Exception as exc:
            case.evidence.append(self._gap("LLM", "LLM summary unavailable", exc))
            response.evidence = case.evidence
            try:
                response.report = DiagnosisReportBuilder().build(response)
            except Exception:
                response.report = None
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
            self.runtime._evidence_loop,
            self.runtime._synthesize,
            self.runtime._evidence_persist,
        ):
            state.update(await node(state))
        return state

