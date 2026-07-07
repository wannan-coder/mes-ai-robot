from __future__ import annotations

import re
from typing import Any, Iterable

from models.support_diagnosis_models import DiagnosisReport, DiagnosisResponse, Evidence, ReportItem
from tools.sanitizer import sanitize_text


INTERNAL_LOG_SUMMARY = re.compile(
    r"^(?:已验证证据显示[:：]\s*)?Found\s+(\d+)\s+(diagnostic|context)\s+log hits\.?$",
    re.IGNORECASE,
)


class DiagnosisReportBuilder:
    """Build a deterministic, user-facing support diagnosis report."""

    def build(self, response: DiagnosisResponse) -> DiagnosisReport:
        evidence = response.evidence or []
        report = DiagnosisReport(
            conclusion=self._conclusion(response),
            status=self._status(response),
            verified_evidence=self._verified_evidence(evidence),
            historical_references=self._historical_references(evidence),
            code_candidates=self._code_candidates(evidence),
            immediate_actions=self._immediate_actions(response),
            verification_steps=self._verification_steps(response),
            long_term_fixes=self._long_term_fixes(response),
            evidence_gaps=self._evidence_gaps(evidence),
            required_inputs=self._required_inputs(response),
        )
        return report

    def _conclusion(self, response: DiagnosisResponse) -> str:
        summary = self._clean(response.summary)
        match = INTERNAL_LOG_SUMMARY.match(summary)
        if match:
            count, scope = match.groups()
            if scope.lower() == "diagnostic":
                return f"日志已命中 {count} 条与当前问题相关的记录，说明当前时间窗内确实存在相关异常；根因仍需结合异常栈、耗时字段、上游返回和调用链继续确认。"
            return f"日志已命中 {count} 条上下文记录，可作为排查入口；是否为当前根因仍需结合异常关键词、traceId/requestId 和调用链确认。"
        if response.diagnosis_level == "probable" and summary and "已验证证据显示" in summary:
            return summary.replace("已验证证据显示", "根因倾向")
        if summary:
            return summary
        if response.diagnosis_level == "verified":
            return "当前已有直接证据命中，可基于下方日志、数据库或代码候选继续确认根因。"
        if response.diagnosis_level == "probable":
            return "当前为根因倾向 / 初步判断，尚未完成当前业务对象的日志或数据库直接验证。"
        return "当前证据不足，需要补充关键信息或恢复工具后继续验证。"

    def _status(self, response: DiagnosisResponse) -> str:
        labels = {
            "verified": "已验证",
            "probable": "初步判断，待日志或数据库验证",
            "insufficient": "线索不足，暂不能判断根因",
        }
        return labels.get(response.diagnosis_level, "线索不足，暂不能判断根因")

    def _verified_evidence(self, evidence: list[Evidence]) -> list[ReportItem]:
        items: list[ReportItem] = []
        for item in evidence:
            if item.type == "log":
                items.append(self._log_item(item))
            elif item.type == "sql" and not item.content.get("not_diagnostic_evidence"):
                items.append(self._sql_item(item))
        return items

    def _log_item(self, item: Evidence) -> ReportItem:
        content = item.content or {}
        hits = content.get("hits") if isinstance(content.get("hits"), list) else []
        attempts = content.get("attempts") if isinstance(content.get("attempts"), list) else []
        hit_count = len(hits) or self._count_from_summary(item.summary)
        title = f"日志：命中 {hit_count} 条相关记录" if hit_count else "日志：已命中相关记录"
        if content.get("diagnostic_scope") == "log_context_observation" or content.get("root_cause_confirmed") is False:
            title = f"日志：命中 {hit_count} 条上下文记录" if hit_count else "日志：命中上下文记录"
        lines: list[str] = []
        attempt = self._first_hit_attempt(attempts)
        if attempt:
            query_parts = []
            if attempt.get("service"):
                query_parts.append(f"服务={attempt['service']}")
            keywords = attempt.get("keywords")
            if isinstance(keywords, list) and keywords:
                query_parts.append("关键词=" + "、".join(str(value) for value in keywords[:5] if value))
            if attempt.get("trace_id"):
                query_parts.append(f"traceId={attempt['trace_id']}")
            if attempt.get("request_id"):
                query_parts.append(f"requestId={attempt['request_id']}")
            time_window = attempt.get("time_window")
            if isinstance(time_window, dict) and time_window.get("raw"):
                query_parts.append(f"时间窗={time_window['raw']}")
            if query_parts:
                lines.append("命中查询：" + "，".join(query_parts))
        for index, hit in enumerate(hits[:3], start=1):
            if isinstance(hit, dict):
                line = self._log_hit_line(hit)
                if line:
                    lines.append(f"日志{index}：{line}")
        if len(attempts) > 1:
            lines.append(f"已执行 {len(attempts)} 轮日志查询 fallback")
        return ReportItem(title=title, detail="\n".join(lines), source=item.source, confidence=str(item.confidence))

    def _sql_item(self, item: Evidence) -> ReportItem:
        content = item.content or {}
        if content.get("root_cause_confirmed") is True:
            title = "Houyi 数据库验证：已命中当前业务数据"
        elif content.get("diagnostic_scope") == "field_length_observation":
            title = "Houyi 字段长度观测：已返回当前业务记录"
        elif content.get("diagnostic_scope") == "candidate_resolution":
            title = "Houyi 业务锚点候选解析"
        elif content.get("diagnostic_scope") == "business_observation":
            title = "Houyi 业务数据观测"
        else:
            title = "Houyi 数据库观测"
        lines = []
        if content.get("template"):
            lines.append(f"模板：{content['template']}")
        if "row_count" in content:
            lines.append(f"返回行数：{content['row_count']}")
        data = content.get("data")
        if isinstance(data, list) and data:
            lines.append("样例：" + self._clean(str(data[:2]))[:240])
        guardrail = content.get("interpretation_guardrail")
        if guardrail:
            lines.append(self._clean(str(guardrail))[:180])
        return ReportItem(title=title, detail="\n".join(lines), source=item.source, confidence=str(item.confidence))

    def _historical_references(self, evidence: list[Evidence]) -> list[ReportItem]:
        items: list[ReportItem] = []
        for item in evidence:
            if item.type != "historical_case":
                continue
            content = item.content or {}
            case = content.get("case") if isinstance(content.get("case"), dict) else {}
            if case:
                title = f"{case.get('case_key') or item.source}：{case.get('title') or item.summary or '历史案例'}"
                lines = []
                if case.get("root_cause"):
                    lines.append("根因模式：" + self._redact_historical_ids(str(case["root_cause"])))
                if case.get("temporary_solution"):
                    lines.append("临时处理：" + self._redact_historical_ids(str(case["temporary_solution"])))
                related_code = case.get("related_code")
                if isinstance(related_code, list) and related_code:
                    lines.append("相关代码：" + "、".join(str(value) for value in related_code[:5]))
                detail = "\n".join(lines)
            else:
                source_key = content.get("source_key") or content.get("source") or item.source
                title = f"{source_key}：{item.summary or '历史参考'}"
                preview = content.get("content_preview") or "\n".join(item.supports)
                detail = self._redact_historical_ids(str(preview or ""))[:500]
            if detail:
                detail += "\n说明：历史案例仅代表相似模式，不代表当前问题已验证。"
            else:
                detail = "说明：历史案例仅代表相似模式，不代表当前问题已验证。"
            items.append(ReportItem(title=self._redact_historical_ids(title), detail=detail, source=item.source, confidence=str(item.confidence)))
            if len(items) >= 3:
                break
        return items

    def _code_candidates(self, evidence: list[Evidence]) -> list[ReportItem]:
        items: list[ReportItem] = []
        for item in evidence:
            if item.type != "graph":
                continue
            modules = item.content.get("modules")
            if not isinstance(modules, list) or not modules:
                items.append(ReportItem(title="代码图谱：找到候选路径", detail=self._clean(item.summary), source=item.source, confidence=str(item.confidence)))
                continue
            lines = []
            for module in modules[:5]:
                if not isinstance(module, dict):
                    continue
                path = module.get("path") or module.get("file") or module.get("name") or module.get("id")
                reason = module.get("reason") or module.get("summary") or module.get("label")
                if path and reason:
                    lines.append(f"{path}：{self._clean(str(reason))[:100]}")
                elif path:
                    lines.append(str(path))
            items.append(ReportItem(
                title=f"代码图谱：定位 {len(modules)} 个候选模块",
                detail="\n".join(lines) + ("\n说明：代码图谱仅表示候选路径，仍需日志或数据库证据验证。" if lines else ""),
                source=item.source,
                confidence=str(item.confidence),
            ))
        return items

    def _immediate_actions(self, response: DiagnosisResponse) -> list[str]:
        actions = []
        text = self._search_text(response)
        if self._is_data_too_long(text):
            actions.extend([
                "先缩短 clinicalSituation / clinical_situation 内容后重试提交。",
                "如果页面允许输入超长文本，先增加前端或服务端长度校验提示，避免继续提交失败。",
            ])
        if self._is_timeout(text):
            actions.extend([
                "先查看命中日志中的异常栈、耗时字段、上游返回码和重试记录。",
                "如果确认上游接口慢，先联系上游服务或按变更流程评估临时超时阈值调整。",
            ])
        actions.extend(self._clean(action) for action in response.next_actions)
        return self._unique(actions)[:6]

    def _verification_steps(self, response: DiagnosisResponse) -> list[str]:
        steps = []
        text = self._search_text(response)
        if any(item.type == "log" and item.content.get("hits") for item in response.evidence):
            steps.append("按命中日志里的 traceId/requestId 追踪同一次调用链，核对调用开始时间、结束时间和超时阈值。")
        if any(item.type == "graph" for item in response.evidence):
            steps.append("对照代码图谱候选模块，检查调用路径、异常包装、超时配置和重试逻辑。")
        if self._is_data_too_long(text):
            steps.append("用 Houyi 字段长度只读模板核对当前业务记录的字段长度、字段定义和实际入参。")
        if any(item.content.get("reason_code") in {"sql_not_primary_path", "sql_template_not_applicable", "sql_auth_failed"} for item in response.evidence):
            steps.append("补充或确认 patientId、orderId、visitId、患者姓名、门诊流水号等业务锚点后，再进行 Houyi 数据验证。")
        if any(item.content.get("reason_code") in {"log_no_hits", "log_query_failed", "log_query_too_broad"} for item in response.evidence):
            steps.append("补充更准确时间窗、traceId/requestId、服务名或接口路径后重新检索日志。")
        return self._unique(steps)

    def _long_term_fixes(self, response: DiagnosisResponse) -> list[str]:
        fixes = []
        text = self._search_text(response)
        if self._is_data_too_long(text):
            fixes.extend([
                "评估字段扩容，例如调整 VARCHAR 长度或改为 TEXT。",
                "增加前端字数限制、输入校验和服务端入参长度校验，返回明确错误提示。",
                "检查导入、重试、自动补全等路径是否绕过长度校验。",
            ])
        if self._is_timeout(text):
            fixes.extend([
                "检查 HTTP client connect/read timeout 配置、连接池耗尽、线程池等待和重试放大。",
                "增加上游接口耗时监控、错误码统计和超时告警。",
                "对非关键链路评估降级、异步化或失败补偿。",
            ])
        return self._unique(fixes)

    def _evidence_gaps(self, evidence: list[Evidence]) -> list[str]:
        gaps = []
        for item in evidence:
            reason = str(item.content.get("reason_code") or "")
            if item.type == "gap":
                label = self._reason_label(reason)
                if label:
                    gaps.append(label)
            elif item.content.get("root_cause_confirmed") is False:
                if item.type == "sql":
                    gaps.append("Houyi 当前仅返回观测数据，尚未证明当前失败根因。")
                elif item.type == "log":
                    gaps.append("日志当前仅命中上下文记录，尚未证明当前失败根因。")
        return self._unique(gaps)[:8]

    def _required_inputs(self, response: DiagnosisResponse) -> list[str]:
        items = []
        slot_map = {
            "time_window": "准确发生时间窗口",
            "business_anchor": "patientId、orderId、visitId、患者姓名或门诊流水号",
            "confirm_business_anchor": "确认候选患者、订单或就诊记录",
            "error_message": "完整错误文本或截图 OCR 文本",
        }
        for slot in response.missing_slots:
            items.append(slot_map.get(slot, slot))
        reason_codes = {str(item.content.get("reason_code") or "") for item in response.evidence}
        if reason_codes & {"log_no_hits", "log_query_too_broad", "log_query_failed"}:
            items.extend(["traceId/requestId", "准确发生时间窗口", "服务名或接口路径"])
        if reason_codes & {"sql_not_primary_path", "sql_template_not_applicable"}:
            items.append("patientId、orderId、visitId、患者姓名或门诊流水号")
        if self._is_timeout(self._search_text(response)):
            items.append("上游接口耗时、响应码或调用链 trace")
        return self._unique(items)[:8]

    def _reason_label(self, reason: str) -> str:
        labels = {
            "log_no_hits": "日志查询条件未命中：需要更准确时间窗、traceId/requestId、服务名或接口路径。",
            "log_query_failed": "日志查询失败：需要检查 ES CLI、日志 profile 或稍后重试。",
            "log_query_too_broad": "日志查询条件过宽：需要补充时间、服务名、traceId/requestId 或错误关键词。",
            "log_profile_missing": "日志配置不完整：需要检查 ES CLI 实例和字段映射。",
            "sql_auth_failed": "Houyi 登录态失效：数据库验证未完成，需要重新登录后再执行只读模板。",
            "sql_not_primary_path": "Houyi 暂未形成数据库验证证据：当前缺少可确认业务锚点。",
            "sql_template_not_applicable": "Houyi 暂未形成数据库验证证据：当前线索不适用已有只读模板。",
            "sql_template_missing": "Houyi 未执行：当前字段或实体未匹配到安全 SQL 模板。",
            "graph_no_candidates": "Graphify 未找到候选代码路径。",
            "graph_unavailable": "Graphify 图谱不可用或未配置。",
            "graph_query_failed": "Graphify 查询失败，需要检查图谱或查询配置。",
        }
        return labels.get(reason, "")

    def _log_hit_line(self, hit: dict[str, Any]) -> str:
        parts = []
        for label, key in (("时间", "timestamp"), ("服务", "service"), ("traceId", "trace_id"), ("requestId", "request_id")):
            value = hit.get(key)
            if value:
                parts.append(f"{label}={value}")
        message = self._clean(str(hit.get("message") or "")).replace("\n", " ")
        if message:
            parts.append(f"摘要={message[:180]}")
        return "，".join(parts)

    def _first_hit_attempt(self, attempts: list[Any]) -> dict[str, Any] | None:
        for attempt in attempts:
            if isinstance(attempt, dict) and int(attempt.get("hit_count") or 0) > 0:
                return attempt
        return None

    def _count_from_summary(self, summary: str) -> int:
        match = re.search(r"Found\s+(\d+)\s+", summary or "", re.IGNORECASE)
        return int(match.group(1)) if match else 0

    def _search_text(self, response: DiagnosisResponse) -> str:
        parts = [response.summary, response.evidence_grade]
        for item in response.evidence:
            parts.extend([item.summary, item.source, str(item.content.get("problem_family") or ""), str(item.content.get("template") or "")])
            case = item.content.get("case")
            if isinstance(case, dict):
                parts.extend(str(value) for value in case.values() if isinstance(value, (str, int, float)))
        return " ".join(parts).lower()

    def _is_data_too_long(self, text: str) -> bool:
        return "data too long" in text or "clinical_situation" in text or "clinicalsituation" in text

    def _is_timeout(self, text: str) -> bool:
        return "timeout" in text or "超时" in text or "generateregisterno" in text

    def _redact_historical_ids(self, text: str) -> str:
        redacted = text
        patterns = [
            r"\bpatientId\s*[:=：]?\s*[A-Za-z0-9_.-]+",
            r"\bpatient_id\s*[:=：]?\s*[A-Za-z0-9_.-]+",
            r"\borderId\s*[:=：]?\s*[A-Za-z0-9_.-]+",
            r"\border_id\s*[:=：]?\s*[A-Za-z0-9_.-]+",
            r"\btraceId\s*[:=：]?\s*[A-Za-z0-9_.-]+",
            r"\btrace_id\s*[:=：]?\s*[A-Za-z0-9_.-]+",
            r"\brequestId\s*[:=：]?\s*[A-Za-z0-9_.-]+",
            r"\brequest_id\s*[:=：]?\s*[A-Za-z0-9_.-]+",
        ]
        for pattern in patterns:
            redacted = re.sub(pattern, "[历史业务ID已脱敏]", redacted, flags=re.IGNORECASE)
        return redacted

    def _clean(self, value: str) -> str:
        return sanitize_text(str(value or "")).strip()

    def _unique(self, values: Iterable[str]) -> list[str]:
        result = []
        seen = set()
        for value in values:
            clean = self._clean(value)
            if clean and clean not in seen:
                result.append(clean)
                seen.add(clean)
        return result
