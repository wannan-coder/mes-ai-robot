from __future__ import annotations

from collections import Counter

from models.support_diagnosis_models import DiagnosisResponse, Evidence, InvestigationCase
from services.diagnosis_report_builder import DiagnosisReportBuilder
from services.evidence_bundle import EvidenceBundle, EvidenceBundleBuilder


class DiagnosisSynthesizer:
    def synthesize(self, case: InvestigationCase) -> DiagnosisResponse:
        bundle = EvidenceBundleBuilder().build(case)
        real_types = {item.type for item in case.evidence if item.type != "gap"}
        confidence = self._confidence(bundle)
        summary = self._summary(case, bundle)
        next_actions = self._next_actions(case)
        stage = "need_more_info" if case.missing_slots and not real_types else "diagnosed"
        response = DiagnosisResponse(
            case_id=case.case_id,
            summary=summary,
            confidence=confidence,
            diagnosis_level=bundle.diagnosis_level,
            evidence_grade=", ".join(bundle.evidence_grade_reasons),
            stage=stage,
            evidence=case.evidence,
            missing_slots=case.missing_slots,
            next_actions=next_actions,
            deep_report_paths=[],
        )
        try:
            response.report = DiagnosisReportBuilder().build(response)
        except Exception:
            response.report = None
        return response

    def _confidence(self, bundle: EvidenceBundle) -> str:
        if bundle.diagnosis_level == "insufficient":
            return "low"
        if bundle.diagnosis_level == "verified":
            direct_types = {item.type for item in bundle.verified_evidence if item.type in {"log", "sql"}}
            graph_types = {item.type for item in bundle.verified_evidence if item.type == "graph"}
            if direct_types and graph_types:
                return "high"
            if "sql" in direct_types and not bundle.gaps:
                return "high"
            return "medium"
        return "medium"

    def _summary(self, case: InvestigationCase, bundle: EvidenceBundle) -> str:
        if bundle.diagnosis_level == "verified":
            direct = self._first_evidence(bundle.verified_evidence, {"sql", "log"})
            if direct:
                return f"已验证证据显示：{direct.summary}"
            graph = self._first_evidence(bundle.verified_evidence, {"graph"})
            if graph:
                return f"已验证证据显示：{graph.summary}"
        if bundle.diagnosis_level == "probable":
            patterns = [
                str(item.content.get("root_cause_pattern") or item.summary)
                for item in bundle.historical_evidence[:2]
                if item.content.get("root_cause_pattern") or item.summary
            ]
            graph = self._first_evidence(bundle.verified_evidence, {"graph"})
            basis = "、".join(patterns[:2])
            if graph:
                basis = f"{basis}；代码图谱找到候选路径" if basis else "代码图谱找到候选路径"
            gap_text = self._gap_summary(bundle.gaps)
            if basis:
                return f"根因倾向：{basis}。{gap_text}因此当前只能作为初步判断，尚不能作为已验证结论。"
            return f"根因倾向已形成，但当前证据仍不足。{gap_text}尚不能作为已验证结论。"
        if case.missing_slots:
            return "诊断线索不足，需要补充关键信息后继续。"
        if bundle.gaps:
            return f"诊断证据不足：{self._gap_summary(bundle.gaps)}"
        return "已完成轻量诊断，但暂未形成明确根因。"

    def _first_evidence(self, evidence: list[Evidence], types: set[str]) -> Evidence | None:
        for item in evidence:
            if item.type in types:
                return item
        return None

    def _gap_summary(self, gaps: list[Evidence]) -> str:
        reason_codes = {str(item.content.get("reason_code") or "") for item in gaps}
        parts = []
        if "log_no_hits" in reason_codes:
            parts.append("当前日志查询条件未命中")
        if "log_query_failed" in reason_codes:
            parts.append("日志查询失败")
        if "sql_auth_failed" in reason_codes:
            parts.append("Houyi 登录态失效，数据库验证未完成")
        if "sql_template_not_applicable" in reason_codes:
            parts.append("当前缺少可确认业务锚点，Houyi 暂未形成数据库验证证据")
        if "sql_not_primary_path" in reason_codes:
            parts.append("当前缺少可确认业务锚点，Houyi 暂未形成数据库验证证据")
        if not parts and gaps:
            parts.append("仍存在证据缺口")
        return "；".join(parts) + ("。" if parts else "")

    def _next_actions(self, case: InvestigationCase) -> list[str]:
        actions = []
        slot_map = {
            "time_window": "补充问题发生时间窗口",
            "business_anchor": "补充 patientId、orderId、visitId、traceId 或接口路径",
            "confirm_business_anchor": "确认候选患者、订单或就诊记录后继续排查",
            "error_message": "补充完整错误文本或截图 OCR 文本",
        }
        for slot in case.missing_slots:
            actions.append(slot_map.get(slot, f"补充 {slot}"))
        gap_sources = [item.source for item in case.evidence if item.type == "gap"]
        for source, _ in Counter(gap_sources).most_common():
            if source == "LogSearch":
                reason_codes = {item.content.get("reason_code") for item in case.evidence if item.type == "gap" and item.source == "LogSearch"}
                if "log_disabled" in reason_codes:
                    actions.append("允许日志检索后确认错误栈和入参")
                elif "log_no_hits" in reason_codes:
                    actions.append("补充更准确时间、traceId/requestId 或服务名后重新检索日志")
                elif "log_query_too_broad" in reason_codes:
                    actions.append("补充时间、traceId、服务名或错误关键词后再检索日志")
                elif "log_query_failed" in reason_codes:
                    actions.append("检查日志查询配置或 ES CLI 错误后重新检索")
                elif "log_profile_missing" in reason_codes:
                    actions.append("检查 ES CLI 日志实例和字段 profile 配置")
                else:
                    actions.append("补充 traceId 后确认错误栈和入参")
            elif source == "Houyi":
                reason_codes = {item.content.get("reason_code") for item in case.evidence if item.type == "gap" and item.source == "Houyi"}
                if "sql_auth_failed" in reason_codes:
                    actions.append("重新登录 Houyi CLI 后再执行只读模板验证")
                elif "sql_disabled" in reason_codes:
                    actions.append("允许 Houyi 只读模板后验证业务数据")
                elif "sql_template_missing" in reason_codes:
                    actions.append("补充 patientId、visitId 或字段信息以匹配 Houyi 只读模板")
                elif "sql_template_not_applicable" in reason_codes:
                    actions.append("补充或确认 patientId、orderId、visitId、患者姓名、门诊流水号等业务锚点后再进行 Houyi 数据验证")
                elif "sql_not_primary_path" in reason_codes:
                    actions.append("优先补充 traceId/requestId、具体时间或可确认业务锚点；拿到业务 ID 后可继续 Houyi 数据验证")
                else:
                    actions.append("复核 Houyi 只读模板执行结果")
            elif source in {"Graphify", "GraphRAG"}:
                actions.append("检查 Graphify 图谱路径或更新业务代码图谱")
        return list(dict.fromkeys(actions)) or ["保留当前 evidence，按候选根因继续人工复核"]
