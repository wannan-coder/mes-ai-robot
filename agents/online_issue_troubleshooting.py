"""
通用在线问题分析 Agent

核心理念：
- Agent 是通用的"问题排查分析师"
- 工具（Graphify、Serena、Houyi）按需动态调用
- LLM 作为分析决策核心，根据问题类型自主选择工具组合

工具调用策略：
- 规则 + LLM 混合：基于线索类型规则调用部分工具，LLM 补充其他调用
- 有 apiPath → 必调用 Serena 分析 API
- 有 orderId → 必调用 Houyi 查询订单
- 有业务关键词 → 必调用 Graphify 查找模块
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

try:
    from langchain_core.language_models import BaseChatModel
    from langchain_core.messages import HumanMessage, SystemMessage
except ModuleNotFoundError:
    BaseChatModel = Any

    class HumanMessage:
        def __init__(self, content: str):
            self.content = content

    class SystemMessage(HumanMessage):
        pass

from models.troubleshooting_models import TroubleshootingClues
from skills_runtime.report_templates import (
    AnalysisEvidence,
    AnalysisResult,
    ReportTemplateRegistry,
)
from skills_runtime.skill_pack import SkillPack, SkillPackLoader
from tools.code_search import CodeSearchTool
from tracing.otel_config import trace_agent_call

# 延迟导入工具，避免循环依赖
_graphify_tool = None
_houyi_tool = None
_serena_tool = None


def _get_graphify_tool():
    global _graphify_tool
    if _graphify_tool is None:
        from tools.graphify_tool import create_graphify_tool
        _graphify_tool = create_graphify_tool()
    return _graphify_tool


def _get_houyi_tool():
    global _houyi_tool
    if _houyi_tool is None:
        from tools.houyi_tool import create_houyi_tool
        _houyi_tool = create_houyi_tool()
    return _houyi_tool


def _get_serena_tool():
    global _serena_tool
    if _serena_tool is None:
        from tools.serena_tool import create_serena_tool
        _serena_tool = create_serena_tool()
    return _serena_tool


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
    "膜片",
    "diaphragm",
    "物流",
    "logistics",
    "工单",
    "加工单",
    "信息单",
]

# 问题类型关键词映射
PROBLEM_TYPE_KEYWORDS = {
    "data_inconsistency": ["不一致", "不同", "差异", "不匹配", "mismatch", "inconsistent", "膜片代码"],
    "api_error": ["超时", "timeout", "500", "502", "503", "报错", "error", "failed", "失败"],
    "business_process": ["卡住", "状态", "stuck", "pending", "处理中", "无法推进", "流程"],
    "logistics": ["物流", "运单", "快递", "配送", "logistics", "waybill", "express"],
}


class OnlineIssueTroubleshootingAgent:
    """通用在线问题分析 Agent

    提供通用的问题分析能力，基于：
    - GraphifyTool: 知识图谱导航，定位相关代码模块
    - SerenaTool: 代码语义分析，理解调用链和方法逻辑
    - HouyiTool: 数据库只读验证，确认数据状态

    工具调用策略：
    - 规则触发：根据线索类型，强制调用相关工具
    - LLM 补充：LLM 根据问题类型，决定是否需要其他工具
    """

    def __init__(
        self,
        llm: BaseChatModel,
        skill_pack: SkillPack | None = None,
        code_search_tool: CodeSearchTool | None = None,
        tools: dict[str, Any] | None = None,
    ):
        self.llm = llm
        self.skill_pack = skill_pack or self._load_default_skill_pack()
        self.code_search_tool = code_search_tool or CodeSearchTool(self._default_search_roots())

        # 工具实例
        self.tools = tools or {}
        self._init_tools()

    def _init_tools(self) -> None:
        """初始化工具实例"""
        if not self.tools:
            try:
                self.tools = {
                    "graphify": _get_graphify_tool(),
                    "houyi": _get_houyi_tool(),
                    "serena": _get_serena_tool(),
                }
            except Exception:
                # 工具初始化失败时使用 None
                self.tools = {}

    @trace_agent_call("online_issue_extract_clues")
    async def extract_clues(self, user_message: str) -> TroubleshootingClues:
        """提取问题线索"""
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

    def classify_problem_type(self, clues: TroubleshootingClues) -> str:
        """根据线索分类问题类型"""
        text = clues.symptom.lower() if clues.symptom else ""

        for problem_type, keywords in PROBLEM_TYPE_KEYWORDS.items():
            if any(kw.lower() in text for kw in keywords):
                return problem_type

        # 基于关键词判断
        if clues.keywords:
            for keyword in clues.keywords:
                for problem_type, keywords in PROBLEM_TYPE_KEYWORDS.items():
                    if any(kw.lower() in keyword.lower() for kw in keywords):
                        return problem_type

        return "default"

    @trace_agent_call("online_issue_plan_analysis")
    async def plan_analysis(self, clues: TroubleshootingClues, problem_type: str) -> dict:
        """规划分析策略

        返回格式:
        {
            "steps": [
                {"tool": "graphify", "method": "find_related_modules", "params": {...}},
                {"tool": "serena", "method": "find_symbol", "params": {...}},
                {"tool": "houyi", "method": "execute_safe_query", "params": {...}},
            ],
            "reasoning": "..."
        }
        """
        steps = []
        reasoning_parts = []

        # 规则触发：根据线索类型强制调用
        # 规则1: 有 API 路径 → 调用 Serena 分析 API
        if clues.api_paths:
            for api_path in clues.api_paths[:3]:  # 最多分析 3 个 API
                steps.append({
                    "tool": "serena",
                    "method": "find_symbol",
                    "params": {"symbol_name": api_path.split("/")[-1]},
                    "reason": f"API 路径 {api_path} 触发 Serena 分析",
                })
            reasoning_parts.append("检测到 API 路径，调用 Serena 分析接口实现")

        # 规则2: 有 orderId → 调用 Houyi 查询订单
        order_id = clues.business_ids.get("orderId") or clues.business_ids.get("order_id")
        if order_id:
            steps.append({
                "tool": "houyi",
                "method": "query_order_info",
                "params": {"order_id": int(order_id)},
                "reason": f"订单 ID {order_id} 触发 Houyi 查询",
            })
            reasoning_parts.append("检测到订单 ID，调用 Houyi 验证数据状态")

        # 规则3: 有业务关键词 → 调用 Graphify 查找模块
        if clues.keywords:
            relevant_keywords = [kw for kw in clues.keywords if len(kw) > 2][:5]
            if relevant_keywords:
                steps.append({
                    "tool": "graphify",
                    "method": "find_related_modules",
                    "params": {"keywords": relevant_keywords},
                    "reason": f"关键词 {relevant_keywords} 触发 Graphify 查找",
                })
                reasoning_parts.append("检测到业务关键词，调用 Graphify 定位相关模块")

        # LLM 补充规划
        if self.llm:
            llm_plan = await self._llm_plan_analysis(clues, problem_type, steps)
            if llm_plan:
                steps.extend(llm_plan.get("additional_steps", []))
                if llm_plan.get("reasoning"):
                    reasoning_parts.append(f"LLM 补充: {llm_plan['reasoning']}")

        return {
            "steps": steps,
            "reasoning": "; ".join(reasoning_parts) if reasoning_parts else "基础分析",
        }

    async def _llm_plan_analysis(
        self,
        clues: TroubleshootingClues,
        problem_type: str,
        existing_steps: list[dict],
    ) -> dict | None:
        """LLM 辅助规划分析步骤"""
        if not self.llm:
            return None

        prompt = f"""你是一个问题分析规划助手。用户遇到了一个技术问题，请根据线索判断是否需要补充其他分析步骤。

问题类型: {problem_type}
症状: {clues.symptom}
业务 ID: {clues.business_ids}
API 路径: {clues.api_paths}
关键词: {clues.keywords}

已规划步骤:
{json.dumps(existing_steps, ensure_ascii=False, indent=2)}

可用工具:
1. graphify: 知识图谱导航
   - find_related_modules(keywords): 根据关键词查找相关代码模块
   - trace_data_flow(source_keyword, target_keyword): 追踪数据流转路径
   - find_api_handlers(api_pattern): 查找 API 路由处理方法
   - get_module_context(node_id): 获取模块上下文

2. serena: 代码语义分析
   - find_symbol(symbol_name): 查找符号定义
   - find_references(symbol_name): 查找符号引用
   - get_call_hierarchy(method_name, direction): 获取调用层级

3. houyi: 数据库只读验证
   - execute_safe_query(sql): 执行只读 SQL
   - query_by_business_id(table, id_field, id_value): 按业务 ID 查询
   - verify_field_value(table, id_field, id_value, field, expected_value): 验证字段值

请判断：
1. 是否需要补充其他步骤？
2. 如果需要，返回 JSON 格式：
{{"additional_steps": [...], "reasoning": "补充原因"}}

如果不需要补充，返回: {{"additional_steps": [], "reasoning": "已有步骤足够"}}
"""

        try:
            response = await self.llm.ainvoke([HumanMessage(content=prompt)])
            content = response.content if hasattr(response, "content") else str(response)

            # 提取 JSON
            json_match = re.search(r"\{[\s\S]*\}", content)
            if json_match:
                return json.loads(json_match.group())
        except Exception:
            pass

        return {"additional_steps": [], "reasoning": "LLM 规划失败，使用基础步骤"}

    @trace_agent_call("online_issue_execute_tools")
    async def execute_tools(self, plan: dict) -> dict[str, Any]:
        """执行工具调用"""
        results = {}

        for step in plan.get("steps", []):
            tool_name = step.get("tool")
            method_name = step.get("method")
            params = step.get("params", {})

            if tool_name not in self.tools:
                results[f"{tool_name}.{method_name}"] = {
                    "success": False,
                    "error": f"Tool '{tool_name}' not available",
                }
                continue

            tool = self.tools[tool_name]
            method = getattr(tool, method_name, None)

            if not method:
                results[f"{tool_name}.{method_name}"] = {
                    "success": False,
                    "error": f"Method '{method_name}' not found in {tool_name}",
                }
                continue

            try:
                import asyncio
                if asyncio.iscoroutinefunction(method):
                    result = await method(**params)
                elif callable(method):
                    result = method(**params)
                else:
                    result = method(**params)

                results[f"{tool_name}.{method_name}"] = result
            except Exception as e:
                results[f"{tool_name}.{method_name}"] = {
                    "success": False,
                    "error": str(e),
                }

        return results

    @trace_agent_call("online_issue_analyze_evidence")
    async def analyze_evidence(
        self,
        clues: TroubleshootingClues,
        tool_results: dict[str, Any],
        problem_type: str,
    ) -> AnalysisResult:
        """综合分析证据，生成分析结果"""
        result = AnalysisResult(
            problem_type=problem_type,
            symptom=clues.symptom,
            business_ids=clues.business_ids,
        )

        # 解析工具结果
        for key, value in tool_results.items():
            if key.startswith("graphify."):
                self._process_graphify_result(result, key, value)
            elif key.startswith("serena."):
                self._process_serena_result(result, key, value)
            elif key.startswith("houyi."):
                self._process_houyi_result(result, key, value)

        # LLM 综合分析
        if self.llm:
            analysis = await self._llm_analyze(clues, tool_results, problem_type)
            if analysis:
                result.root_cause = analysis.get("root_cause", "")
                result.possible_causes = analysis.get("possible_causes", [])
                result.recommendations = analysis.get("recommendations", [])

        # 添加默认建议
        if not result.recommendations:
            result.recommendations = self._get_default_recommendations(problem_type)

        # 添加下一步
        result.next_steps = self._get_next_steps(tool_results)

        return result

    def _process_graphify_result(
        self,
        result: AnalysisResult,
        key: str,
        value: Any,
    ) -> None:
        """处理 Graphify 工具结果"""
        if not value:
            return

        if "find_related_modules" in key:
            modules = value if isinstance(value, list) else []
            for mod in modules[:10]:
                result.code_entries.append({
                    "path": mod.get("source_file", ""),
                    "line": 0,
                    "preview": mod.get("label", ""),
                    "type": "graphify_module",
                })
            result.evidence.append(AnalysisEvidence(
                category="code",
                source="Graphify",
                content={"modules_found": len(modules)},
            ))

        elif "trace_data_flow" in key:
            paths = value if isinstance(value, list) else []
            for path in paths[:5]:
                nodes = path.get("nodes", [])
                if nodes:
                    result.call_chains.append({
                        "nodes": [n.get("label", "") for n in nodes],
                        "length": path.get("length", 0),
                    })

        elif "find_api_handlers" in key:
            handlers = value if isinstance(value, list) else []
            for handler in handlers[:5]:
                result.api_endpoints.append({
                    "path": handler.get("path", ""),
                    "method_name": handler.get("method", ""),
                    "source_file": handler.get("file", ""),
                })

    def _process_serena_result(
        self,
        result: AnalysisResult,
        key: str,
        value: Any,
    ) -> None:
        """处理 Serena 工具结果"""
        if not value or isinstance(value, dict) and not value.get("success", True):
            return

        if "find_symbol" in key:
            symbol = value.get("symbol", {}) if isinstance(value, dict) else value
            result.code_entries.append({
                "path": symbol.get("file_path", ""),
                "line": symbol.get("line", 0),
                "preview": symbol.get("name", ""),
                "type": symbol.get("kind", "unknown"),
            })
            result.evidence.append(AnalysisEvidence(
                category="code",
                source="Serena",
                content={"symbol": symbol.get("name", "unknown")},
            ))

        elif "find_references" in key:
            refs = value.get("references", []) if isinstance(value, dict) else []
            result.evidence.append(AnalysisEvidence(
                category="code",
                source="Serena",
                content={"references_found": len(refs)},
            ))

        elif "get_call_hierarchy" in key:
            hierarchy = value.get("hierarchy", []) if isinstance(value, dict) else []
            nodes = [h.get("name", "") for h in hierarchy]
            if nodes:
                result.call_chains.append({
                    "nodes": nodes,
                    "direction": value.get("direction", "unknown"),
                })

    def _process_houyi_result(
        self,
        result: AnalysisResult,
        key: str,
        value: Any,
    ) -> None:
        """处理 Houyi 工具结果"""
        if not value:
            return

        if isinstance(value, dict):
            if not value.get("success", True):
                return

            data = value.get("data", [])
            if data:
                for row in data[:10]:
                    for field_name, field_value in row.items():
                        result.db_verification.append({
                            "field_name": field_name,
                            "value": field_value,
                            "table_name": value.get("cluster", "unknown"),
                        })

                result.evidence.append(AnalysisEvidence(
                    category="database",
                    source="Houyi",
                    content={"rows_found": len(data)},
                ))

    async def _llm_analyze(
        self,
        clues: TroubleshootingClues,
        tool_results: dict[str, Any],
        problem_type: str,
    ) -> dict | None:
        """LLM 综合分析"""
        if not self.llm:
            return None

        # 简化工具结果用于 LLM
        simplified_results = {}
        for key, value in tool_results.items():
            if isinstance(value, dict):
                simplified_results[key] = {
                    k: v for k, v in value.items()
                    if k in ["success", "data", "symbol", "references", "hierarchy", "modules_found", "rows_found"]
                }
            elif isinstance(value, list):
                simplified_results[key] = {"count": len(value), "items": value[:3]}
            else:
                simplified_results[key] = str(value)[:200]

        prompt = f"""你是一个技术问题分析专家。请根据以下信息，分析问题根因并给出建议。

问题类型: {problem_type}
症状: {clues.symptom}
业务 ID: {clues.business_ids}
API 路径: {clues.api_paths}

分析证据:
{json.dumps(simplified_results, ensure_ascii=False, indent=2)}

请分析并返回 JSON 格式结果:
{{
    "root_cause": "问题根因分析（一句话）",
    "possible_causes": ["可能原因1", "可能原因2"],
    "recommendations": ["建议1", "建议2"]
}}
"""

        try:
            response = await self.llm.ainvoke([HumanMessage(content=prompt)])
            content = response.content if hasattr(response, "content") else str(response)

            json_match = re.search(r"\{[\s\S]*\}", content)
            if json_match:
                return json.loads(json_match.group())
        except Exception:
            pass

        return None

    def _get_default_recommendations(self, problem_type: str) -> list[str]:
        """获取默认建议"""
        defaults = {
            "data_inconsistency": [
                "检查数据来源接口，确认取值逻辑是否正确",
                "对比不同系统/接口的数据来源",
                "排查是否存在并发写入导致的数据覆盖",
            ],
            "api_error": [
                "检查下游服务状态",
                "查看相关日志确认具体错误信息",
                "检查数据库查询是否存在慢查询",
            ],
            "business_process": [
                "检查状态变更条件是否满足",
                "排查是否有异常数据阻断流程",
                "确认下游依赖是否正常",
            ],
            "logistics": [
                "查询物流详情确认当前状态",
                "联系物流供应商确认配送情况",
            ],
            "default": [
                "进一步收集日志和错误信息",
                "确认问题复现步骤",
            ],
        }
        return defaults.get(problem_type, defaults["default"])

    def _get_next_steps(self, tool_results: dict[str, Any]) -> list[str]:
        """获取下一步建议"""
        steps = []

        if not any(k.startswith("houyi.") for k in tool_results):
            steps.append("如果需要验证数据，可调用 Houyi 执行只读 SQL 查询")

        if not any(k.startswith("serena.") for k in tool_results):
            steps.append("如果需要分析代码调用链，可调用 Serena 进行语义分析")

        if not steps:
            steps.append("分析已完成，如有需要可进一步调查特定细节")

        return steps

    @trace_agent_call("online_issue_process")
    async def process(self, state: dict[str, Any]) -> dict[str, Any]:
        """处理问题分析请求"""
        messages = state.get("messages", [])
        if not messages:
            return state

        user_message = getattr(messages[-1], "content", str(messages[-1]))
        try:
            from agents.support_diagnosis import SupportDiagnosisAgent
            from models.support_diagnosis_models import SupportDiagnosisRequest

            support_agent = SupportDiagnosisAgent()
            diagnosis = await support_agent.diagnose(
                SupportDiagnosisRequest(message=user_message, source=state.get("source", "chat"))
            )
            report = support_agent.render_markdown(diagnosis)
            return {
                **state,
                "sub_results": {
                    **state.get("sub_results", {}),
                    "online_issue_troubleshooting": report,
                },
            }
        except Exception:
            pass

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

        # 分类问题类型
        problem_type = self.classify_problem_type(clues)

        # 规划分析步骤
        plan = await self.plan_analysis(clues, problem_type)

        # 执行工具调用
        tool_results = await self.execute_tools(plan)

        # 综合分析
        analysis_result = await self.analyze_evidence(clues, tool_results, problem_type)

        # 生成报告
        template = ReportTemplateRegistry.select_template(problem_type)
        report = template.render(analysis_result)

        return {
            **state,
            "sub_results": {
                **state.get("sub_results", {}),
                "online_issue_troubleshooting": report,
            },
        }

    def _render_missing_clues(self, clues: TroubleshootingClues) -> str:
        missing = []
        if not clues.time_window:
            missing.append("时间窗口")
        if not (clues.business_ids or clues.api_paths or clues.trace_ids):
            missing.append("业务标识（订单ID、API路径、traceId等）")
        if not clues.symptom:
            missing.append("问题描述")

        return (
            "在线问题排查需要至少提供以下线索中的 2 项：\n"
            "- 时间窗口\n"
            "- 业务标识（订单ID、API路径、traceId等）\n"
            "- 问题描述\n\n"
            f"当前缺少: {', '.join(missing)}\n"
            "请补充相关信息，以便进行问题分析。"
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
                    "通用在线问题排查分析。基于 Graphify、Serena、Houyi 工具，"
                    "动态分析代码、数据、调用链，生成问题分析报告。"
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
            "workProduceId",
            "加工单ID",
        ]
        for name in names:
            patterns = [
                rf"{re.escape(name)}\s*[:=：]\s*([A-Za-z0-9_-]{{4,}})",
                rf'["\']?{re.escape(name)}["\']?\s*[:=]\s*(\d+)',
                rf'\\\\["\']?{re.escape(name)}\\\\["\']?\s*[:=]\s*(\d+)',
            ]
            for pattern in patterns:
                match = re.search(pattern, text, flags=re.IGNORECASE)
                if match:
                    business_ids[name] = match.group(1)
                    break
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
    def _dedupe(values: list[str]) -> list[str]:
        seen = set()
        result = []
        for value in values:
            if not value or value in seen:
                continue
            seen.add(value)
            result.append(value)
        return result


