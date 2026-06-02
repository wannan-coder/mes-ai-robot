"""
报告模板系统 - 根据问题类型选择合适的报告格式

支持的问题类型：
- default: 通用默认模板
- data_inconsistency: 数据不一致类问题（如膜片代码不一致）
- api_error: API 错误类问题（如接口超时、500 错误）
- business_process: 业务流程类问题（如订单状态卡住）
- logistics: 物流相关类问题（如运单延误）
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class AnalysisEvidence:
    """分析证据"""
    category: str  # code, database, log, api
    source: str  # 来源工具或系统
    content: dict[str, Any]  # 具体内容
    confidence: float = 1.0  # 置信度 0-1


@dataclass
class AnalysisResult:
    """通用分析结果数据结构"""
    # 基本信息
    problem_type: str = "default"
    symptom: str = ""
    business_ids: dict[str, str] = field(default_factory=dict)
    analysis_time: str = field(default_factory=lambda: datetime.now().isoformat())

    # 分析证据
    evidence: list[AnalysisEvidence] = field(default_factory=list)

    # 代码分析结果
    code_entries: list[dict[str, Any]] = field(default_factory=list)
    call_chains: list[dict[str, Any]] = field(default_factory=list)
    api_endpoints: list[dict[str, Any]] = field(default_factory=list)

    # 数据库验证结果
    db_verification: list[dict[str, Any]] = field(default_factory=list)

    # 根因分析
    root_cause: str = ""
    possible_causes: list[str] = field(default_factory=list)

    # 建议
    recommendations: list[str] = field(default_factory=list)
    next_steps: list[str] = field(default_factory=list)

    # 元数据
    metadata: dict[str, Any] = field(default_factory=dict)


class ReportTemplate(ABC):
    """报告模板基类"""

    @property
    @abstractmethod
    def name(self) -> str:
        """模板名称"""
        pass

    @property
    @abstractmethod
    def description(self) -> str:
        """模板描述"""
        pass

    @abstractmethod
    def render(self, result: AnalysisResult) -> str:
        """渲染报告为 Markdown"""
        pass

    def _format_section(self, title: str, content: str, level: int = 2) -> str:
        """格式化章节"""
        prefix = "#" * level
        return f"\n{prefix} {title}\n\n{content}\n"

    def _format_list(self, items: list[str], ordered: bool = False) -> str:
        """格式化列表"""
        if not items:
            return "- (无)\n"
        lines = []
        for i, item in enumerate(items, 1):
            if ordered:
                lines.append(f"{i}. {item}")
            else:
                lines.append(f"- {item}")
        return "\n".join(lines) + "\n"

    def _format_table(self, headers: list[str], rows: list[list[str]]) -> str:
        """格式化表格"""
        if not rows:
            return "| " + " | ".join(headers) + " |\n"
        lines = [
            "| " + " | ".join(headers) + " |",
            "| " + " | ".join(["---"] * len(headers)) + " |"
        ]
        for row in rows:
            lines.append("| " + " | ".join(row) + " |")
        return "\n".join(lines) + "\n"

    def _format_code_block(self, code: str, language: str = "") -> str:
        """格式化代码块"""
        return f"\n```{language}\n{code}\n```\n"

    def _format_mermaid_flowchart(self, nodes: list[str], edges: list[tuple[str, str, str]]) -> str:
        """生成 Mermaid 流程图"""
        lines = ["```mermaid", "graph TD"]
        for source, target, label in edges:
            lines.append(f"    {source}[{source}] -->|{label}| {target}[{target}]")
        lines.append("```")
        return "\n".join(lines) + "\n"


class DefaultReportTemplate(ReportTemplate):
    """默认通用报告模板"""

    @property
    def name(self) -> str:
        return "default"

    @property
    def description(self) -> str:
        return "通用问题分析报告模板"

    def render(self, result: AnalysisResult) -> str:
        lines = []

        # 标题
        lines.append("# 在线问题分析报告")
        lines.append("")
        lines.append(f"> 分析时间: {result.analysis_time}")
        lines.append("")

        # 1. 问题概述
        lines.append("## 1. 问题概述")
        lines.append("")
        lines.append(f"- **问题类型**: {self._get_problem_type_label(result.problem_type)}")
        lines.append(f"- **症状描述**: {result.symptom}")
        for key, value in result.business_ids.items():
            lines.append(f"- **{key}**: {value}")
        lines.append("")

        # 2. 分析证据
        if result.evidence:
            lines.append("## 2. 分析证据")
            lines.append("")
            self._render_evidence(lines, result.evidence)

        # 3. 代码分析
        if result.code_entries or result.call_chains or result.api_endpoints:
            lines.append("## 3. 代码分析")
            lines.append("")
            if result.api_endpoints:
                lines.append("### 3.1 相关接口")
                for api in result.api_endpoints:
                    lines.append(f"- `{api.get('path', '未知')}` - {api.get('method_name', '未知方法')}")
                lines.append("")
            if result.code_entries:
                lines.append("### 3.2 代码入口")
                for entry in result.code_entries:
                    lines.append(f"- `{entry.get('path', '未知文件')}:{entry.get('line', 0)}` - {entry.get('preview', '')}")
                lines.append("")
            if result.call_chains:
                lines.append("### 3.3 调用链")
                for chain in result.call_chains:
                    nodes = chain.get("nodes", [])
                    if nodes:
                        lines.append(f"  {' → '.join(nodes)}")
                lines.append("")

        # 4. 数据库验证
        if result.db_verification:
            lines.append("## 4. 数据库验证")
            lines.append("")
            rows = []
            for field in result.db_verification:
                rows.append([
                    field.get("field_name", "未知字段"),
                    str(field.get("value", "无")),
                    str(field.get("expected_value", "无")),
                    field.get("table_name", "未知表")
                ])
            lines.append(self._format_table(
                ["字段", "实际值", "预期值", "来源表"],
                rows
            ))

        # 5. 根因分析
        if result.root_cause or result.possible_causes:
            lines.append("## 5. 根因分析")
            lines.append("")
            if result.root_cause:
                lines.append(result.root_cause)
                lines.append("")
            if result.possible_causes:
                lines.append("**可能原因：**")
                lines.append(self._format_list(result.possible_causes))

        # 6. 建议与下一步
        lines.append("## 6. 建议与下一步")
        lines.append("")
        if result.recommendations:
            lines.append("**修复建议：**")
            lines.append(self._format_list(result.recommendations, ordered=True))
        if result.next_steps:
            lines.append("**后续调查步骤：**")
            lines.append(self._format_list(result.next_steps, ordered=True))

        return "\n".join(lines)

    def _render_evidence(self, lines: list[str], evidence: list[AnalysisEvidence]) -> None:
        """渲染证据列表"""
        category_labels = {
            "code": "代码",
            "database": "数据库",
            "log": "日志",
            "api": "接口",
        }
        for i, ev in enumerate(evidence, 1):
            lines.append(f"### 2.{i} {ev.source}")
            lines.append(f"- **类型**: {category_labels.get(ev.category, ev.category)}")
            lines.append(f"- **置信度**: {ev.confidence:.0%}")
            for key, value in ev.content.items():
                lines.append(f"- **{key}**: {value}")
            lines.append("")

    def _get_problem_type_label(self, problem_type: str) -> str:
        """获取问题类型标签"""
        labels = {
            "default": "通用问题",
            "data_inconsistency": "数据不一致",
            "api_error": "API 错误",
            "business_process": "业务流程异常",
            "logistics": "物流问题",
        }
        return labels.get(problem_type, problem_type)


class DataInconsistencyTemplate(ReportTemplate):
    """数据不一致类问题报告模板

    适用于：
    - 膜片代码不一致
    - 订单状态不同步
    - 多系统数据差异
    """

    @property
    def name(self) -> str:
        return "data_inconsistency"

    @property
    def description(self) -> str:
        return "数据不一致问题分析报告模板"

    def render(self, result: AnalysisResult) -> str:
        lines = []

        # 标题
        lines.append("# 数据不一致问题分析报告")
        lines.append("")
        lines.append(f"> 分析时间: {result.analysis_time}")
        lines.append("")

        # 1. 问题描述
        lines.append("## 1. 问题描述")
        lines.append("")
        lines.append(f"- **症状**: {result.symptom}")
        for key, value in result.business_ids.items():
            lines.append(f"- **{key}**: {value}")
        lines.append("")

        # 2. 数据差异分析
        lines.append("## 2. 数据差异分析")
        lines.append("")
        if result.db_verification:
            lines.append("### 2.1 数据库字段对比")
            lines.append("")
            rows = []
            for field in result.db_verification:
                match = "✅ 一致" if field.get("match", True) else "❌ 不一致"
                rows.append([
                    field.get("field_name", "未知字段"),
                    str(field.get("value", "无")),
                    str(field.get("expected_value", "无")),
                    field.get("source", field.get("table_name", "未知表")),
                    match
                ])
            lines.append(self._format_table(
                ["字段", "实际值", "预期值", "来源", "状态"],
                rows
            ))

        # 3. 数据来源追踪
        if result.api_endpoints:
            lines.append("### 2.2 数据取值来源")
            lines.append("")
            for api in result.api_endpoints:
                lines.append(f"**接口**: `{api.get('path', '未知路径')}`")
                lines.append(f"- **实现类**: `{api.get('controller_class', '未知')}`")
                lines.append(f"- **方法**: `{api.get('method_name', '未知方法')}`")
                if api.get('diaphragm_source'):
                    lines.append(f"- **数据来源**: `{api.get('diaphragm_source')}`")
                if api.get('diaphragm_logic'):
                    lines.append(f"- **取值逻辑**: {api.get('diaphragm_logic')}")
                lines.append("")

        # 4. 调用链分析
        if result.call_chains:
            lines.append("## 3. 调用链分析")
            lines.append("")
            for i, chain in enumerate(result.call_chains, 1):
                nodes = chain.get("nodes", [])
                if nodes:
                    lines.append(f"**链路 {i}**: {' → '.join(nodes)}")
                    lines.append("")

        # 5. 根因分析
        lines.append("## 4. 根因分析")
        lines.append("")
        if result.root_cause:
            lines.append(result.root_cause)
        elif result.possible_causes:
            lines.append("经分析，可能导致数据不一致的原因如下：")
            lines.append(self._format_list(result.possible_causes, ordered=True))
        else:
            lines.append("暂未确定根因，建议进一步调查。")
        lines.append("")

        # 6. 修复建议
        lines.append("## 5. 修复建议")
        lines.append("")
        if result.recommendations:
            lines.append(self._format_list(result.recommendations, ordered=True))
        else:
            lines.append("1. 建议与业务方确认正确的数据值")
            lines.append("2. 检查数据同步机制是否正常")
            lines.append("3. 排查是否有并发写入导致的数据覆盖")
        lines.append("")

        return "\n".join(lines)


class ApiErrorTemplate(ReportTemplate):
    """API 错误类问题报告模板

    适用于：
    - 接口超时
    - 500 错误
    - 接口返回异常
    """

    @property
    def name(self) -> str:
        return "api_error"

    @property
    def description(self) -> str:
        return "API 错误问题分析报告模板"

    def render(self, result: AnalysisResult) -> str:
        lines = []

        # 标题
        lines.append("# 接口错误分析报告")
        lines.append("")
        lines.append(f"> 分析时间: {result.analysis_time}")
        lines.append("")

        # 1. 错误概述
        lines.append("## 1. 错误概述")
        lines.append("")
        lines.append(f"- **症状**: {result.symptom}")
        for key, value in result.business_ids.items():
            if key in ["apiPath", "traceId", "errorCode"]:
                lines.append(f"- **{key}**: `{value}`")
            else:
                lines.append(f"- **{key}**: {value}")
        lines.append("")

        # 2. API 信息
        if result.api_endpoints:
            lines.append("## 2. 接口信息")
            lines.append("")
            for api in result.api_endpoints:
                lines.append(f"### 2.1 `{api.get('path', '未知路径')}`")
                lines.append(f"- **控制器**: `{api.get('controller_class', '未知')}`")
                lines.append(f"- **方法名**: `{api.get('method_name', '未知方法')}`")
                lines.append(f"- **源文件**: `{api.get('source_file', '未知文件')}`")
                lines.append("")

        # 3. 调用链分析
        if result.call_chains:
            lines.append("## 3. 调用链分析")
            lines.append("")
            lines.append("```mermaid")
            lines.append("graph TD")
            for chain in result.call_chains:
                nodes = chain.get("nodes", [])
                for i in range(len(nodes) - 1):
                    lines.append(f"    {nodes[i]} --> {nodes[i+1]}")
            lines.append("```")
            lines.append("")

        # 4. 可能原因
        lines.append("## 4. 可能原因")
        lines.append("")
        if result.possible_causes:
            lines.append(self._format_list(result.possible_causes, ordered=True))
        else:
            lines.append("1. 下游服务响应慢")
            lines.append("2. 数据库查询耗时")
            lines.append("3. 网络连接问题")
        lines.append("")

        # 5. 根因分析
        if result.root_cause:
            lines.append("## 5. 根因分析")
            lines.append("")
            lines.append(result.root_cause)
            lines.append("")

        # 6. 建议
        lines.append("## 6. 建议措施")
        lines.append("")
        if result.recommendations:
            lines.append(self._format_list(result.recommendations, ordered=True))
        lines.append("")

        return "\n".join(lines)


class BusinessProcessTemplate(ReportTemplate):
    """业务流程类问题报告模板

    适用于：
    - 订单状态卡住
    - 流程无法推进
    - 状态机异常
    """

    @property
    def name(self) -> str:
        return "business_process"

    @property
    def description(self) -> str:
        return "业务流程问题分析报告模板"

    def render(self, result: AnalysisResult) -> str:
        lines = []

        # 标题
        lines.append("# 业务流程异常分析报告")
        lines.append("")
        lines.append(f"> 分析时间: {result.analysis_time}")
        lines.append("")

        # 1. 问题概述
        lines.append("## 1. 问题概述")
        lines.append("")
        lines.append(f"- **症状**: {result.symptom}")
        for key, value in result.business_ids.items():
            lines.append(f"- **{key}**: {value}")
        lines.append("")

        # 2. 当前状态
        if result.db_verification:
            lines.append("## 2. 当前状态")
            lines.append("")
            for field in result.db_verification:
                lines.append(f"- **{field.get('field_name', '未知字段')}**: {field.get('value', '无')}")
                if field.get('expected_value'):
                    lines.append(f"  - 预期值: {field.get('expected_value')}")
            lines.append("")

        # 3. 状态流转分析
        if result.call_chains:
            lines.append("## 3. 状态流转分析")
            lines.append("")
            lines.append("相关状态变更逻辑：")
            lines.append("")
            for chain in result.call_chains:
                nodes = chain.get("nodes", [])
                if nodes:
                    lines.append(f"- {' → '.join(nodes)}")
            lines.append("")

        # 4. 阻塞原因分析
        lines.append("## 4. 阻塞原因分析")
        lines.append("")
        if result.root_cause:
            lines.append(result.root_cause)
        elif result.possible_causes:
            lines.append(self._format_list(result.possible_causes, ordered=True))
        else:
            lines.append("需要进一步分析状态变更条件和前置依赖。")
        lines.append("")

        # 5. 建议
        lines.append("## 5. 处理建议")
        lines.append("")
        if result.recommendations:
            lines.append(self._format_list(result.recommendations, ordered=True))
        else:
            lines.append("1. 检查状态变更条件是否满足")
            lines.append("2. 排查是否有异常数据阻断流程")
            lines.append("3. 确认下游依赖是否正常")
        lines.append("")

        return "\n".join(lines)


class LogisticsTemplate(ReportTemplate):
    """物流相关类问题报告模板

    适用于：
    - 运单延误
    - 物流信息缺失
    - 配送异常
    """

    @property
    def name(self) -> str:
        return "logistics"

    @property
    def description(self) -> str:
        return "物流问题分析报告模板"

    def render(self, result: AnalysisResult) -> str:
        lines = []

        # 标题
        lines.append("# 物流问题分析报告")
        lines.append("")
        lines.append(f"> 分析时间: {result.analysis_time}")
        lines.append("")

        # 1. 问题概述
        lines.append("## 1. 问题概述")
        lines.append("")
        lines.append(f"- **症状**: {result.symptom}")
        for key, value in result.business_ids.items():
            lines.append(f"- **{key}**: {value}")
        lines.append("")

        # 2. 物流信息
        if result.db_verification:
            lines.append("## 2. 物流信息")
            lines.append("")
            for field in result.db_verification:
                lines.append(f"- **{field.get('field_name', '未知字段')}**: {field.get('value', '无')}")
            lines.append("")

        # 3. 分析
        if result.root_cause:
            lines.append("## 3. 问题分析")
            lines.append("")
            lines.append(result.root_cause)
            lines.append("")

        # 4. 建议
        lines.append("## 4. 处理建议")
        lines.append("")
        if result.recommendations:
            lines.append(self._format_list(result.recommendations, ordered=True))
        else:
            lines.append("1. 查询物流详情确认当前状态")
            lines.append("2. 联系物流供应商确认配送情况")
        lines.append("")

        return "\n".join(lines)


class ReportTemplateRegistry:
    """报告模板注册表"""

    _templates: dict[str, ReportTemplate] = {}

    @classmethod
    def register(cls, template: ReportTemplate) -> None:
        """注册模板"""
        cls._templates[template.name] = template

    @classmethod
    def get(cls, name: str) -> ReportTemplate:
        """获取模板"""
        if name not in cls._templates:
            return cls._templates.get("default", DefaultReportTemplate())
        return cls._templates[name]

    @classmethod
    def select_template(cls, problem_type: str) -> ReportTemplate:
        """根据问题类型选择模板"""
        return cls.get(problem_type)

    @classmethod
    def list_templates(cls) -> list[dict[str, str]]:
        """列出所有模板"""
        return [
            {"name": t.name, "description": t.description}
            for t in cls._templates.values()
        ]


# 注册默认模板
ReportTemplateRegistry.register(DefaultReportTemplate())
ReportTemplateRegistry.register(DataInconsistencyTemplate())
ReportTemplateRegistry.register(ApiErrorTemplate())
ReportTemplateRegistry.register(BusinessProcessTemplate())
ReportTemplateRegistry.register(LogisticsTemplate())
