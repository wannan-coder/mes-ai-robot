from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel

from models.troubleshooting_models import TroubleshootingClues, TroubleshootingReport
from skills_runtime.report_renderer import TriageReportRenderer
from skills_runtime.skill_pack import SkillPack, SkillPackLoader
from tools.code_search import CodeSearchTool
from tracing.otel_config import trace_agent_call


DEFAULT_SKILL_PATH = r"D:\gitlab\ls-ai-workspace\skills\online-issue-troubleshooting"

TROUBLESHOOTING_KEYWORDS = [
    "error",
    "exception",
    "timeout",
    "failed",
    "traceId",
    "requestId",
    "orderId",
    "patientId",
    "taskId",
    "线上",
    "生产",
    "排查",
    "报错",
    "超时",
    "异常",
    "状态",
    "不一致",
    "日志",
]


class OnlineIssueTroubleshootingAgent:
    """Phase-1 online issue triage agent.

    This node intentionally stays read-only. Phase 1 loads the skill pack,
    checks whether user clues are actionable, locates likely code entries,
    and reports missing log/SQL evidence explicitly.
    """

    def __init__(
        self,
        llm: BaseChatModel,
        skill_pack: SkillPack | None = None,
        code_search_tool: CodeSearchTool | None = None,
        report_renderer: TriageReportRenderer | None = None,
    ):
        self.llm = llm
        self.skill_pack = skill_pack or self._load_default_skill_pack()
        self.code_search_tool = code_search_tool or CodeSearchTool(self._default_search_roots())
        self.report_renderer = report_renderer or TriageReportRenderer()

    @trace_agent_call("online_issue_extract_clues")
    async def extract_clues(self, user_message: str) -> TroubleshootingClues:
        """Extract enough deterministic clues for phase-1 routing and search."""
        time_window = self._extract_time_window(user_message)
        api_paths = self._extract_api_paths(user_message)
        trace_ids = self._extract_named_values(user_message, ["traceId", "trace_id", "requestId", "request_id"])
        business_ids = self._extract_business_ids(user_message)
        symptom = self._extract_symptom(user_message)

        keywords = []
        keywords.extend(api_paths)
        keywords.extend(trace_ids)
        keywords.extend(business_ids.values())
        keywords.extend(self._extract_domain_keywords(user_message))

        return TroubleshootingClues(
            time_window=time_window,
            business_ids=business_ids,
            symptom=symptom,
            api_paths=api_paths,
            trace_ids=trace_ids,
            keywords=self._dedupe(keywords),
        )

    def has_minimum_clues(self, clues: TroubleshootingClues) -> bool:
        return clues.completeness_count() >= 2

    @trace_agent_call("online_issue_locate_code")
    async def locate_code_entry(self, clues: TroubleshootingClues):
        queries = []
        queries.extend(clues.api_paths)
        queries.extend(clues.trace_ids)
        queries.extend(clues.business_ids.values())
        queries.extend(clues.keywords)
        if not queries and clues.symptom:
            queries.extend(self._extract_domain_keywords(clues.symptom))
        return await self.code_search_tool.search_many(self._dedupe(queries))

    @trace_agent_call("online_issue_process")
    async def process(self, state: dict[str, Any]) -> dict[str, Any]:
        messages = state.get("messages", [])
        if not messages:
            return state

        user_message = getattr(messages[-1], "content", str(messages[-1]))
        clues = await self.extract_clues(user_message)

        if not self.has_minimum_clues(clues):
            result = self._render_missing_clues(clues)
            return {
                **state,
                "sub_results": {
                    **state.get("sub_results", {}),
                    "online_issue_troubleshooting": result,
                },
            }

        code_entries = await self.locate_code_entry(clues)
        service_scope = self._derive_service_scope(code_entries)
        report = TroubleshootingReport(
            time_window=clues.time_window,
            business_ids=clues.business_ids,
            symptom=clues.symptom,
            service_scope=service_scope,
            code_entries=code_entries,
            conclusion=(
                "Phase 1 completed the minimum read-only triage setup and code-entry lookup. "
                "The conclusion is preliminary until log and SQL evidence are connected."
            ),
            evidence_gaps=[
                "Log platform search is not connected in phase 1.",
                "Houyi read-only SQL verification is not connected in phase 1.",
            ],
            next_steps=[
                "Connect a log search adapter or MCP tool and correlate by time window, service, traceId/requestId, and business ID.",
                "Connect a guarded Houyi SELECT-only SQL adapter for data-related verification.",
                "Return to the located code entries to confirm branches, status transitions, retry behavior, and exception handling.",
            ],
        )

        return {
            **state,
            "sub_results": {
                **state.get("sub_results", {}),
                "online_issue_troubleshooting": self.report_renderer.render(report),
            },
        }

    def _render_missing_clues(self, clues: TroubleshootingClues) -> str:
        missing = []
        if not clues.time_window:
            missing.append("time window")
        if not (clues.business_ids or clues.api_paths or clues.trace_ids):
            missing.append("business identifier, API path, traceId, or requestId")
        if not clues.symptom:
            missing.append("symptom")

        return (
            "Online issue troubleshooting needs at least 2 of these 3 clue categories before investigation: "
            "time window, business identifier/API path/traceId/requestId, and symptom.\n\n"
            f"Missing: {', '.join(missing)}.\n"
            "Please provide the missing clue so I can locate the service and code entry first."
        )

    @staticmethod
    def _load_default_skill_pack() -> SkillPack:
        configured = os.getenv("SKILL_ONLINE_ISSUE_PATH", DEFAULT_SKILL_PATH)
        try:
            return SkillPackLoader().load(configured, name="online-issue-troubleshooting")
        except (FileNotFoundError, NotADirectoryError, OSError):
            fallback_path = Path(configured)
            return SkillPack(
                name="online-issue-troubleshooting",
                path=fallback_path,
                system_prompt=(
                    "Read-only online issue troubleshooting. Locate code first, then logs, "
                    "then read-only SQL, and report evidence gaps."
                ),
            )

    @staticmethod
    def _default_search_roots() -> list[str]:
        configured = os.getenv("TROUBLESHOOTING_CODE_ROOTS", "")
        if configured:
            return [root.strip() for root in re.split(r"[;|]", configured) if root.strip()]

        cwd = Path.cwd()
        candidates = [cwd, cwd / ".code"]
        return [str(path) for path in candidates if path.exists()]

    @staticmethod
    def _extract_time_window(text: str) -> str:
        patterns = [
            r"\d{4}[-/]\d{1,2}[-/]\d{1,2}\s+\d{1,2}:\d{2}(?:\s*[~-]\s*\d{1,2}:\d{2})?",
            r"\d{1,2}:\d{2}\s*[~-]\s*\d{1,2}:\d{2}",
            r"(?:今天|昨日|昨天|前天|刚才|最近|上午|下午|晚上|凌晨)[^，,。；;\n]{0,30}",
        ]
        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                return match.group(0).strip()
        return ""

    @staticmethod
    def _extract_api_paths(text: str) -> list[str]:
        return re.findall(r"/[A-Za-z0-9_./{}:-]+", text)

    @staticmethod
    def _extract_named_values(text: str, names: list[str]) -> list[str]:
        values = []
        for name in names:
            pattern = rf"{re.escape(name)}\s*[:=：]\s*([A-Za-z0-9_.:-]+)"
            values.extend(re.findall(pattern, text, flags=re.IGNORECASE))
        return values

    @staticmethod
    def _extract_business_ids(text: str) -> dict[str, str]:
        business_ids: dict[str, str] = {}
        names = [
            "orderId",
            "order_id",
            "订单号",
            "订单ID",
            "patientId",
            "patient_id",
            "患者ID",
            "taskId",
            "task_id",
            "任务ID",
            "workOrderId",
            "工单ID",
        ]
        for name in names:
            pattern = rf"{re.escape(name)}\s*[:=：]?\s*([A-Za-z0-9_-]{{4,}})"
            match = re.search(pattern, text, flags=re.IGNORECASE)
            if match:
                business_ids[name] = match.group(1)
        return business_ids

    @staticmethod
    def _extract_symptom(text: str) -> str:
        if any(keyword in text for keyword in TROUBLESHOOTING_KEYWORDS):
            return text.strip()[:500]
        return ""

    @staticmethod
    def _extract_domain_keywords(text: str) -> list[str]:
        keywords = [keyword for keyword in TROUBLESHOOTING_KEYWORDS if keyword in text]
        camel_names = re.findall(r"\b[A-Za-z][A-Za-z0-9]*(?:Service|Controller|Handler|Job|Consumer|Mapper)\b", text)
        table_names = re.findall(r"\b[a-z][a-z0-9_]{3,}\b", text)
        return keywords + camel_names + table_names[:5]

    @staticmethod
    def _derive_service_scope(code_entries) -> list[str]:
        scope = []
        for entry in code_entries[:5]:
            parts = Path(entry.path).parts
            for marker in ("agents", "api", "services", "tasks", "mcp_local"):
                if marker in parts:
                    idx = parts.index(marker)
                    if idx + 1 < len(parts):
                        scope.append(f"{marker}/{parts[idx + 1]}")
                    else:
                        scope.append(marker)
                    break
        return OnlineIssueTroubleshootingAgent._dedupe(scope)

    @staticmethod
    def _dedupe(values: list[str]) -> list[str]:
        seen = set()
        result = []
        for value in values:
            if not value or value in seen:
                continue
            seen.add(value)
            result.append(value)
        return result
