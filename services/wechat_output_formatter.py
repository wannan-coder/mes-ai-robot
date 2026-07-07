from __future__ import annotations

import os
import re
from typing import Iterable

from models.support_diagnosis_models import DiagnosisResponse, DiagnosisStreamEvent, Evidence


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
        blocks = [
            self._diagnosis_block(response),
            self._grade_block(response),
            self._evidence_block(response.evidence),
            self._next_actions_block(response),
        ]
        return self.split_blocks(block for block in blocks if block.strip())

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
        lines = [
            "【置信度】",
            f"诊断等级：{response.diagnosis_level}",
            f"置信度：{response.confidence}",
        ]
        if response.evidence_grade:
            lines.append(f"证据分级：{self.markdown_to_plain(response.evidence_grade)}")
        return "\n".join(lines)

    def _evidence_block(self, evidence_items: list[Evidence]) -> str:
        if not evidence_items:
            return "【证据状态】\n• 暂无外部证据"
        lines = ["【证据状态】"]
        for item in evidence_items[:8]:
            source = item.source or item.type
            reason = item.content.get("reason_code") if isinstance(item.content, dict) else ""
            scope = item.content.get("diagnostic_scope") if isinstance(item.content, dict) else ""
            summary = self.markdown_to_plain(item.summary)
            suffix = f"（{reason}）" if reason else ""
            if scope:
                suffix += f" {scope}"
            lines.append(f"• {source}：{summary[:120]}{suffix}")
        if len(evidence_items) > 8:
            lines.append(f"• 其余证据：{len(evidence_items) - 8} 条")
        return "\n".join(lines)

    def _next_actions_block(self, response: DiagnosisResponse) -> str:
        if response.missing_slots:
            missing = "、".join(response.missing_slots)
            prefix = f"缺失线索：{missing}\n"
        else:
            prefix = ""
        if not response.next_actions:
            return f"【下一步建议】\n{prefix}• 暂无明确下一步建议"
        actions = "\n".join(f"{index}. {self.markdown_to_plain(action)}" for index, action in enumerate(response.next_actions[:6], start=1))
        return f"【下一步建议】\n{prefix}{actions}"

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
