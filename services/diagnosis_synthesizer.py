from __future__ import annotations

from collections import Counter

from models.support_diagnosis_models import DiagnosisResponse, Evidence, InvestigationCase


class DiagnosisSynthesizer:
    def synthesize(self, case: InvestigationCase) -> DiagnosisResponse:
        real_types = {item.type for item in case.evidence if item.type != "gap"}
        confidence = self._confidence(real_types)
        summary = self._summary(case)
        next_actions = self._next_actions(case)
        stage = "need_more_info" if case.missing_slots and not real_types else "diagnosed"
        return DiagnosisResponse(
            case_id=case.case_id,
            summary=summary,
            confidence=confidence,
            stage=stage,
            evidence=case.evidence,
            missing_slots=case.missing_slots,
            next_actions=next_actions,
            deep_report_paths=[],
        )

    def _confidence(self, real_types: set[str]) -> str:
        if not real_types:
            return "low"
        direct_types = real_types.intersection({"log", "sql"})
        if direct_types and len(real_types.intersection({"graph", "log", "sql"})) >= 2:
            return "high"
        return "medium"

    def _summary(self, case: InvestigationCase) -> str:
        for evidence in case.evidence:
            if evidence.type == "historical_case" and evidence.source != "DiagnosisMemory":
                return evidence.summary
        for evidence in case.evidence:
            if evidence.type == "historical_case":
                return str(evidence.content.get("root_cause_pattern") or evidence.summary)
        for evidence in case.evidence:
            if evidence.type in {"graph", "sql", "log"}:
                return evidence.summary
        if case.missing_slots:
            return "诊断线索不足，需要补充关键信息后继续。"
        return "已完成轻量诊断，但暂未形成明确根因。"

    def _next_actions(self, case: InvestigationCase) -> list[str]:
        actions = []
        slot_map = {
            "time_window": "补充问题发生时间窗口",
            "business_anchor": "补充 patientId、orderId、visitId、traceId 或接口路径",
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
                    actions.append("补充更准确时间、traceId 或服务名后重新检索日志")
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
                    actions.append("补充 patientId、orderId 或 visitId 后再进行 Houyi 数据验证")
                else:
                    actions.append("复核 Houyi 只读模板执行结果")
            elif source in {"Graphify", "GraphRAG"}:
                actions.append("检查 Graphify 图谱路径或更新业务代码图谱")
        return list(dict.fromkeys(actions)) or ["保留当前 evidence，按候选根因继续人工复核"]
