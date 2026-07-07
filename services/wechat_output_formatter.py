from __future__ import annotations

import os
import re
from typing import Iterable

from models.support_diagnosis_models import DiagnosisResponse, DiagnosisStreamEvent, Evidence


HIDDEN_USER_EVIDENCE_SOURCES = {"LLM", "DiagnosisStore"}
GENERIC_LOG_SUMMARY_PATTERN = re.compile(r"^Found\s+\d+\s+(?:diagnostic|context)\s+log hits$", re.IGNORECASE)


class WeChatOutputFormatter:
    """Render diagnosis output as WeCom-friendly plain text.

    Web pages can render Markdown directly, but WeCom robot text messages should
    avoid raw headings, tables, and code fences. This formatter keeps the same
    diagnosis data while producing stable plain-text blocks.
    """

    def __init__(self, max_chunk_chars: int = 1000, send_progress: bool = True) -> None:
        self.max_chunk_chars = max(200, max_chunk_chars)
        self.send_progress = send_progress

    @classmethod
    def from_env(cls) -> "WeChatOutputFormatter":
        return cls(
            max_chunk_chars=int(os.getenv("WECHAT_MAX_CHUNK_CHARS", "1000")),
            send_progress=os.getenv("WECHAT_SEND_PROGRESS", "true").lower() in {"1", "true", "yes", "on"},
        )

    def format_response(self, response: DiagnosisResponse) -> list[str]:
        if response.report:
            return self.split_blocks(self._report_plain_blocks(response))
        blocks = [
            self._diagnosis_block(response),
            self._grade_block(response),
            self._evidence_block(response.evidence),
            self._next_actions_block(response),
        ]
        return self.split_blocks(block for block in blocks if block.strip())

    def format_markdown_response(self, response: DiagnosisResponse) -> str:
        """Render final diagnosis as WeCom markdown without leaking internals."""
        if response.report:
            return "\n\n".join(self._report_markdown_blocks(response))
        sections = [
            self._markdown_diagnosis_block(response),
            self._markdown_status_block(response),
            self._markdown_evidence_sources_block(response.evidence),
            self._markdown_evidence_gaps_block(response.evidence),
            self._markdown_next_actions_block(response),
        ]
        return "\n\n".join(section for section in sections if section.strip())

    def format_progress(self, event: DiagnosisStreamEvent) -> str:
        if not self.send_progress:
            return ""
        if event.event == "started":
            return "已收到，开始诊断..."
        if event.event == "step" and event.status == "done" and event.step in {"case_build", "graphify_locate", "log_search", "houyi_verify"}:
            message = self.markdown_to_plain(event.message or event.title).strip()
            return message[:160]
        return ""

    def markdown_to_plain(self, text: str) -> str:
        if not text:
            return ""
        text = self._strip_code_fences(text)
        text = self._convert_tables(text)
        lines = []
        for raw_line in text.splitlines():
            line = raw_line.rstrip()
            heading = re.match(r"^\s{0,3}#{1,6}\s+(.+?)\s*$", line)
            if heading:
                lines.append(f"【{heading.group(1).strip()}】")
                continue
            line = re.sub(r"^\s*>\s?", "", line)
            line = re.sub(r"^\s*[-*+]\s+", "• ", line)
            line = re.sub(r"^\s*(\d+)[.)]\s+", r"\1. ", line)
            line = re.sub(r"\*\*(.+?)\*\*", r"\1", line)
            line = re.sub(r"__(.+?)__", r"\1", line)
            line = re.sub(r"`([^`]+)`", r"\1", line)
            line = line.replace("***", "").replace("___", "")
            lines.append(line)
        return self._collapse_blank_lines("\n".join(lines)).strip()

    def split_blocks(self, blocks: Iterable[str]) -> list[str]:
        chunks: list[str] = []
        current = ""
        for block in blocks:
            clean = self.markdown_to_plain(block).strip()
            if not clean:
                continue
            if len(clean) > self.max_chunk_chars:
                if current:
                    chunks.append(current.strip())
                    current = ""
                chunks.extend(self._split_long_block(clean))
                continue
            candidate = f"{current}\n\n{clean}".strip() if current else clean
            if len(candidate) <= self.max_chunk_chars:
                current = candidate
            else:
                if current:
                    chunks.append(current.strip())
                current = clean
        if current:
            chunks.append(current.strip())
        return chunks or ["诊断完成，但暂无可展示内容。"]

    def _diagnosis_block(self, response: DiagnosisResponse) -> str:
        summary = self.markdown_to_plain(response.summary)
        return f"【诊断结论】\n{summary or '暂无诊断摘要'}"

    def _grade_block(self, response: DiagnosisResponse) -> str:
        status = self._diagnosis_status_label(response)
        lines = [
            "【判断状态】",
            f"状态：{status}",
        ]
        return "\n".join(lines)

    def _evidence_block(self, evidence_items: list[Evidence]) -> str:
        sources = self._evidence_source_lines(evidence_items)
        gaps = self._evidence_gap_lines(evidence_items)
        if not sources and not gaps:
            return "【证据状态】\n• 暂无外部证据"
        lines = ["【证据状态】"]
        if sources:
            lines.append("证据来源：")
            lines.extend(f"• {line}" for line in sources[:6])
        if gaps:
            lines.append("证据缺口：")
            lines.extend(f"• {line}" for line in gaps[:6])
        return "\n".join(lines)

    def _next_actions_block(self, response: DiagnosisResponse) -> str:
        if response.missing_slots:
            missing = "、".join(response.missing_slots)
            prefix = f"缺失线索：{missing}\n"
        else:
            prefix = ""
        actions = self._next_action_lines(response)
        if not actions:
            return f"【下一步建议】\n{prefix}• 暂无明确下一步建议"
        action_text = "\n".join(f"{index}. {action}" for index, action in enumerate(actions, start=1))
        return f"【下一步建议】\n{prefix}{action_text}"

    def _strip_code_fences(self, text: str) -> str:
        return re.sub(r"```[\s\S]*?```", "代码块已省略，请在网页端查看完整内容。", text)

    def _convert_tables(self, text: str) -> str:
        lines = text.splitlines()
        converted: list[str] = []
        index = 0
        while index < len(lines):
            line = lines[index]
            if "|" not in line or index + 1 >= len(lines) or not self._is_table_separator(lines[index + 1]):
                converted.append(line)
                index += 1
                continue
            headers = self._split_table_line(line)
            index += 2
            while index < len(lines) and "|" in lines[index]:
                cells = self._split_table_line(lines[index])
                pairs = []
                for header, cell in zip(headers, cells):
                    if header or cell:
                        pairs.append(f"{header}：{cell}" if header else cell)
                if pairs:
                    converted.append("；".join(pairs))
                index += 1
        return "\n".join(converted)

    def _split_table_line(self, line: str) -> list[str]:
        return [cell.strip() for cell in line.strip().strip("|").split("|")]

    def _is_table_separator(self, line: str) -> bool:
        cells = self._split_table_line(line)
        return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell or "") for cell in cells)

    def _split_long_block(self, block: str) -> list[str]:
        chunks: list[str] = []
        current = ""
        for line in block.splitlines():
            candidate = f"{current}\n{line}".strip() if current else line
            if len(candidate) <= self.max_chunk_chars:
                current = candidate
                continue
            if current:
                chunks.append(current.strip())
            while len(line) > self.max_chunk_chars:
                chunks.append(line[:self.max_chunk_chars].strip())
                line = line[self.max_chunk_chars:]
            current = line
        if current:
            chunks.append(current.strip())
        return chunks

    def _collapse_blank_lines(self, text: str) -> str:
        return re.sub(r"\n{3,}", "\n\n", text)

    def _report_plain_blocks(self, response: DiagnosisResponse) -> list[str]:
        report = response.report
        if not report:
            return []
        blocks = [
            f"【诊断结论】\n{report.conclusion or response.summary or '暂无诊断摘要'}\n状态：{report.status or self._diagnosis_status_label(response)}",
        ]
        evidence_lines = self._report_item_lines(report.verified_evidence)
        if evidence_lines:
            blocks.append("【已验证证据】\n" + "\n".join(evidence_lines))
        historical_lines = self._report_item_lines(report.historical_references)
        if historical_lines:
            blocks.append("【历史参考】\n" + "\n".join(historical_lines))
        action_lines = self._numbered_lines(
            list(report.immediate_actions) + list(report.verification_steps) + list(report.long_term_fixes)
        )
        if action_lines:
            blocks.append("【处理建议】\n" + "\n".join(action_lines))
        gap_lines = self._numbered_lines(list(report.evidence_gaps) + list(report.required_inputs))
        if gap_lines:
            blocks.append("【证据缺口】\n" + "\n".join(gap_lines))
        return blocks

    def _report_markdown_blocks(self, response: DiagnosisResponse) -> list[str]:
        report = response.report
        if not report:
            return []
        blocks = [
            f"## 诊断结论\n{report.conclusion or response.summary or '暂无诊断摘要'}\n\n## 判断状态\n{report.status or self._diagnosis_status_label(response)}",
        ]
        evidence = self._report_item_markdown(report.verified_evidence)
        if evidence:
            blocks.append("## 已验证证据\n" + evidence)
        history = self._report_item_markdown(report.historical_references)
        if history:
            blocks.append("## 历史参考\n" + history)
        actions = self._numbered_lines(list(report.immediate_actions) + list(report.verification_steps) + list(report.long_term_fixes))
        if actions:
            blocks.append("## 处理建议\n" + "\n".join(actions))
        gaps = self._numbered_lines(list(report.evidence_gaps) + list(report.required_inputs))
        if gaps:
            blocks.append("## 证据缺口\n" + "\n".join(gaps))
        return blocks

    def _report_item_lines(self, items) -> list[str]:
        lines = []
        for item in items[:5]:
            title = self.markdown_to_plain(item.title)
            detail = self.markdown_to_plain(item.detail)
            lines.append(f"• {title}")
            for detail_line in detail.splitlines()[:5]:
                if detail_line.strip():
                    lines.append(f"  - {detail_line.strip()}")
        return lines

    def _report_item_markdown(self, items) -> str:
        lines = []
        for item in items[:5]:
            lines.append(f"- **{item.title}**")
            for detail_line in self.markdown_to_plain(item.detail).splitlines()[:5]:
                if detail_line.strip():
                    lines.append(f"  - {detail_line.strip()}")
            if item.source:
                lines.append(f"  - 来源：{item.source}")
        return "\n".join(lines)

    def _numbered_lines(self, values: list[str]) -> list[str]:
        clean_values = []
        seen = set()
        for value in values:
            clean = self.markdown_to_plain(value)
            if clean and clean not in seen:
                clean_values.append(clean)
                seen.add(clean)
        return [f"{index}. {value}" for index, value in enumerate(clean_values[:8], start=1)]

    def _markdown_diagnosis_block(self, response: DiagnosisResponse) -> str:
        summary = self._diagnosis_summary(response)
        return f"## 诊断结论\n{summary or '暂无诊断摘要'}"

    def _markdown_status_block(self, response: DiagnosisResponse) -> str:
        return f"## 判断状态\n{self._diagnosis_status_label(response)}"

    def _markdown_evidence_sources_block(self, evidence_items: list[Evidence]) -> str:
        lines = self._evidence_source_lines(evidence_items)
        if not lines:
            return "## 证据来源\n- 暂无直接证据"
        return "## 证据来源\n" + "\n".join(f"- {line}" for line in lines[:8])

    def _markdown_evidence_gaps_block(self, evidence_items: list[Evidence]) -> str:
        lines = self._evidence_gap_lines(evidence_items)
        if not lines:
            return "## 证据缺口\n- 暂无明显证据缺口"
        return "## 证据缺口\n" + "\n".join(f"- {line}" for line in lines[:8])

    def _markdown_next_actions_block(self, response: DiagnosisResponse) -> str:
        actions = self._next_action_lines(response)
        if not actions:
            return "## 下一步建议\n- 暂无明确下一步建议"
        return "## 下一步建议\n" + "\n".join(f"{index}. {action}" for index, action in enumerate(actions, start=1))

    def _diagnosis_status_label(self, response: DiagnosisResponse) -> str:
        labels = {
            "verified": "已验证",
            "probable": "初步判断，待日志或数据库验证",
            "insufficient": "线索不足，暂不能判断根因",
        }
        return labels.get(response.diagnosis_level, "线索不足，暂不能判断根因")

    def _evidence_source_lines(self, evidence_items: list[Evidence]) -> list[str]:
        lines: list[str] = []
        historical_count = sum(1 for item in evidence_items if item.type == "historical_case")
        if historical_count:
            lines.append(f"历史相似案例：{historical_count} 条，仅说明历史模式相似，不代表当前问题已验证")
        for item in evidence_items:
            if item.source in HIDDEN_USER_EVIDENCE_SOURCES:
                continue
            if item.type == "gap" or item.content.get("not_diagnostic_evidence"):
                continue
            if item.type == "historical_case":
                continue
            elif item.type == "graph":
                lines.append(self._graph_evidence_detail(item))
            elif item.type == "log":
                lines.append(self._log_evidence_detail(item))
            elif item.type == "sql":
                if item.content.get("root_cause_confirmed") is True:
                    lines.append("Houyi 数据库验证：已命中当前业务数据")
                else:
                    detail = self._sql_observation_detail(item)
                    lines.append(f"Houyi：{detail}")
            else:
                summary = self.markdown_to_plain(item.summary) or item.source
                lines.append(f"{item.source}：{summary[:120]}")
        return list(dict.fromkeys(lines))

    def _evidence_gap_lines(self, evidence_items: list[Evidence]) -> list[str]:
        lines: list[str] = []
        for item in evidence_items:
            if item.source in HIDDEN_USER_EVIDENCE_SOURCES:
                continue
            if item.type != "gap" and not item.content.get("not_diagnostic_evidence"):
                continue
            reason = str(item.content.get("reason_code") or "")
            lines.append(self._reason_label(reason, item))
        return list(dict.fromkeys(line for line in lines if line))

    def _diagnosis_summary(self, response: DiagnosisResponse) -> str:
        summary = self.markdown_to_plain(response.summary)
        if summary and not GENERIC_LOG_SUMMARY_PATTERN.fullmatch(summary):
            return summary
        log_items = [item for item in response.evidence if item.type == "log" and item.content.get("hits")]
        if log_items:
            hit_count = len(log_items[0].content.get("hits") or [])
            scope = str(log_items[0].content.get("diagnostic_scope") or "")
            if scope == "log_error_match":
                return f"当前日志已命中 {hit_count} 条与问题关键词匹配的记录，说明故障在当前查询条件下确实出现；根因仍需要结合命中日志中的异常栈、耗时字段和上游返回继续定位。"
            return f"当前日志已命中 {hit_count} 条上下文记录，可作为排查入口；是否为根因仍需结合异常关键词、traceId/requestId 和调用链进一步确认。"
        return summary

    def _log_evidence_detail(self, item: Evidence) -> str:
        content = item.content or {}
        hits = content.get("hits") if isinstance(content.get("hits"), list) else []
        attempts = content.get("attempts") if isinstance(content.get("attempts"), list) else []
        hit_count = len(hits) or self._count_from_summary(item.summary)
        lines = [f"日志：命中 {hit_count} 条相关记录" if hit_count else "日志：已命中当前问题相关记录"]
        matched_attempt = self._first_hit_attempt(attempts)
        if matched_attempt:
            query_parts = []
            service = matched_attempt.get("service")
            if service:
                query_parts.append(f"服务={service}")
            keywords = matched_attempt.get("keywords")
            if isinstance(keywords, list) and keywords:
                query_parts.append("关键词=" + "、".join(str(value) for value in keywords[:5] if value))
            trace_id = matched_attempt.get("trace_id")
            request_id = matched_attempt.get("request_id")
            if trace_id:
                query_parts.append(f"traceId={trace_id}")
            if request_id:
                query_parts.append(f"requestId={request_id}")
            time_window = matched_attempt.get("time_window")
            if isinstance(time_window, dict) and time_window.get("raw"):
                query_parts.append(f"时间窗={time_window['raw']}")
            if query_parts:
                lines.append("  - 命中查询：" + "，".join(query_parts))
        for index, hit in enumerate(hits[:2], start=1):
            if not isinstance(hit, dict):
                continue
            desc = self._log_hit_line(hit)
            if desc:
                lines.append(f"  - 日志{index}：{desc}")
        if attempts:
            total_attempts = len(attempts)
            if total_attempts > 1:
                lines.append(f"  - 已执行 {total_attempts} 轮日志查询 fallback")
        return "\n".join(lines)

    def _log_hit_line(self, hit: dict) -> str:
        parts = []
        for label, key in (("时间", "timestamp"), ("服务", "service"), ("traceId", "trace_id")):
            value = hit.get(key)
            if value:
                parts.append(f"{label}={value}")
        message = self.markdown_to_plain(str(hit.get("message") or "")).replace("\n", " ").strip()
        if message:
            parts.append(f"摘要={message[:160]}")
        return "，".join(parts)

    def _first_hit_attempt(self, attempts: object) -> dict | None:
        if not isinstance(attempts, list):
            return None
        for attempt in attempts:
            if isinstance(attempt, dict) and int(attempt.get("hit_count") or 0) > 0:
                return attempt
        return None

    def _count_from_summary(self, summary: str) -> int:
        match = re.search(r"Found\s+(\d+)\s+", summary or "", re.IGNORECASE)
        return int(match.group(1)) if match else 0

    def _graph_evidence_detail(self, item: Evidence) -> str:
        modules = item.content.get("modules")
        if not isinstance(modules, list) or not modules:
            return "代码图谱：找到可能相关的代码路径"
        lines = [f"代码图谱：定位 {len(modules)} 个候选模块"]
        for module in modules[:3]:
            if not isinstance(module, dict):
                continue
            path = module.get("path") or module.get("file") or module.get("name") or module.get("id")
            reason = module.get("reason") or module.get("summary") or module.get("label")
            if path and reason:
                lines.append(f"  - {path}：{str(reason)[:80]}")
            elif path:
                lines.append(f"  - {path}")
        return "\n".join(lines)

    def _next_action_lines(self, response: DiagnosisResponse) -> list[str]:
        actions: list[str] = []
        log_hit = any(item.type == "log" and item.content.get("hits") for item in response.evidence)
        graph_hit = any(item.type == "graph" and item.content.get("modules") for item in response.evidence)
        sql_primary_gap = any(item.content.get("reason_code") == "sql_not_primary_path" for item in response.evidence)
        if log_hit:
            actions.append("先展开命中日志，查看异常栈、耗时字段、上游返回码和重试记录，确认超时发生在外部接口、网络层还是内部等待。")
            actions.append("按命中日志里的 traceId/requestId 追踪同一次调用链，核对调用开始时间、结束时间和超时阈值。")
        if graph_hit:
            actions.append("结合代码图谱候选模块，检查 generateRegisterNo 调顺丰接口的 HTTP client 超时配置、重试逻辑和异常包装。")
        if sql_primary_gap and not log_hit:
            actions.append("当前缺少可确认业务锚点；补充 traceId/requestId、patientId/orderId/visitId、患者姓名或门诊流水号后，可继续 Houyi 数据侧验证。")
        for action in response.next_actions:
            clean = self.markdown_to_plain(action)
            if clean:
                actions.append(clean)
        return list(dict.fromkeys(actions))[:6]

    def _reason_label(self, reason_code: str, item: Evidence) -> str:
        labels = {
            "log_no_hits": "日志未命中：当前时间窗、traceId/requestId 或关键词未查到匹配日志",
            "log_query_failed": "日志查询失败：需要检查日志检索配置或稍后重试",
            "log_query_too_broad": "日志条件过宽：需要补充时间、服务名、traceId/requestId 或错误关键词",
            "log_profile_missing": "日志配置不完整：需要检查 ES CLI 实例和字段映射",
            "log_disabled": "日志检索未启用",
            "sql_template_not_applicable": "Houyi 暂未形成数据库验证证据：缺少可确认业务锚点，可补充 patientId、orderId、visitId、患者姓名或门诊流水号",
            "sql_not_primary_path": "Houyi 暂未形成数据库验证证据：当前缺少可确认业务锚点，需结合日志或补充业务 ID 后继续",
            "sql_template_missing": "Houyi 未执行：当前字段或实体未匹配到安全 SQL 模板",
            "sql_auth_failed": "Houyi 登录态失效：需要重新登录后再执行只读验证",
            "sql_query_failed": "Houyi 查询失败：需要检查 SQL 字段、表结构或权限",
            "sql_no_rows": "Houyi 已查询但未找到匹配业务记录",
            "sql_disabled": "Houyi 数据库验证未启用",
            "sql_anchor_resolution_disabled": "Houyi 锚点解析未启用",
            "sql_schema_observed": "Houyi 已读取表结构：只能作为背景信息，不能证明当前请求已失败",
            "sql_text_to_sql_unavailable": "Houyi 受控 SQL 生成不可用：LLM 配置未启用",
            "sql_text_to_sql_failed": "Houyi 受控 SQL 生成或修复失败",
            "graph_no_candidates": "代码图谱未找到候选路径",
            "graph_unavailable": "代码图谱不可用",
            "graph_query_failed": "代码图谱查询失败",
        }
        if reason_code in labels:
            return labels[reason_code]
        summary = self.markdown_to_plain(item.summary)
        return summary or "仍存在证据缺口"

    def _sql_observation_detail(self, item: Evidence) -> str:
        scope = item.content.get("diagnostic_scope")
        rows = item.content.get("data") or []
        if scope == "candidate_resolution":
            count = len(rows) if isinstance(rows, list) else 0
            return f"已完成业务锚点候选解析，找到 {count} 个候选；需确认后才能继续数据库验证"
        if scope == "anchor_resolution":
            count = len(rows) if isinstance(rows, list) else 0
            return f"已根据门诊流水号等线索解析业务锚点，候选数 {count}；唯一匹配后可继续日志/Houyi 验证"
        if scope == "business_observation":
            count = len(rows) if isinstance(rows, list) else 0
            return f"已完成业务数据观测，返回 {count} 条记录；该结果需要结合日志确认失败原因"
        if scope == "schema_observation":
            return "已读取表结构，只能作为背景信息，不能证明当前请求已失败"
        template = item.content.get("template")
        columns = item.content.get("columns") or []
        if template and template.startswith("visit_field_length_by_"):
            field_length = self._first_column_value(rows, columns, "field_length")
            if field_length is not None:
                return f"当前记录字段长度为 {field_length}，只能作为现状观测，不能单独证明失败请求字段超长"
            return "已查询字段长度，但该结果只能作为现状观测，不能单独证明失败请求字段超长"
        return "已查询到相关数据，但该结果需要结合日志或请求入参解释"

    def _first_column_value(self, rows: object, columns: object, column: str) -> object | None:
        if not isinstance(rows, list) or not rows:
            return None
        first = rows[0]
        if isinstance(first, dict):
            return first.get(column)
        if isinstance(first, list) and isinstance(columns, list) and column in columns:
            index = columns.index(column)
            if index < len(first):
                return first[index]
        return None
