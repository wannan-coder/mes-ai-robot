"""
膜片代码分析相关数据模型
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class APIEndpoint:
    """API 端点信息"""
    path: str
    method: str  # GET, POST, etc.
    controller_class: str
    method_name: str
    source_file: str
    source_location: str | None = None

    # 膜片取值相关信息
    diaphragm_source: str = ""  # 数据来源（表名.字段名）
    diaphragm_logic: str = ""  # 取值逻辑描述
    call_chain: list[CallChainNode] = field(default_factory=list)


@dataclass
class CallChainNode:
    """调用链节点"""
    class_name: str
    method_name: str
    source_file: str
    line_number: int | None
    snippet: str = ""  # 关键代码片段


@dataclass
class DatabaseField:
    """数据库字段信息"""
    table_name: str
    field_name: str
    value: Any
    expected_value: Any | None = None
    source: str = ""  # 来源接口


@dataclass
class DiaphragmAnalysisResult:
    """膜片代码分析结果"""
    # 基本信息
    order_id: int
    symptom: str

    # 接口分析结果
    api_endpoints: list[APIEndpoint] = field(default_factory=list)

    # 数据库验证结果
    db_fields: list[DatabaseField] = field(default_factory=list)

    # 根因分析
    root_cause: str = ""

    # 建议
    recommendations: list[str] = field(default_factory=list)


@dataclass
class TroubleshootingReport:
    """问题排查报告"""
    # 问题概述
    title: str
    symptom: str
    business_ids: dict[str, str]

    # 接口分析
    api_analysis: list[dict] = field(default_factory=list)

    # 调用链
    call_chains: list[dict] = field(default_factory=list)

    # 数据库验证
    db_verification: list[dict] = field(default_factory=list)

    # 根因分析
    root_cause: str = ""

    # 修复建议
    recommendations: list[str] = field(default_factory=list)

    # 元数据
    metadata: dict = field(default_factory=dict)

    def to_markdown(self) -> str:
        """生成 Markdown 格式报告"""
        lines = []

        # 标题
        lines.append(f"# {self.title}")
        lines.append("")

        # 问题概述
        lines.append("## 1. 问题概述")
        lines.append(f"- **症状**: {self.symptom}")
        for key, value in self.business_ids.items():
            lines.append(f"- **{key}**: {value}")
        lines.append("")

        # 接口分析
        if self.api_analysis:
            lines.append("## 2. 接口分析")
            lines.append("")
            for i, api in enumerate(self.api_analysis, 1):
                lines.append(f"### 2.{i} {api.get('path', 'Unknown API')}")
                lines.append(f"- **实现类**: `{api.get('controller_class', 'Unknown')}`")
                lines.append(f"- **方法**: `{api.get('method_name', 'Unknown')}`")
                lines.append(f"- **膜片来源**: {api.get('diaphragm_source', 'Unknown')}")
                lines.append(f"- **取值逻辑**: {api.get('diaphragm_logic', 'Unknown')}")
                lines.append("")

        # 调用链分析
        if self.call_chains:
            lines.append("## 3. 调用链分析")
            lines.append("")
            lines.append("```mermaid")
            lines.append("graph TD")
            for chain in self.call_chains:
                for j, node in enumerate(chain.get("nodes", [])):
                    if j < len(chain.get("nodes", [])) - 1:
                        next_node = chain["nodes"][j + 1]
                        lines.append(f"    {node} --> {next_node}")
            lines.append("```")
            lines.append("")

        # 数据库验证
        if self.db_verification:
            lines.append("## 4. 数据库验证")
            lines.append("")
            lines.append("| 字段 | 实际值 | 预期值 | 来源表 |")
            lines.append("|------|--------|--------|--------|")
            for field in self.db_verification:
                lines.append(
                    f"| {field.get('field_name', 'Unknown')} "
                    f"| {field.get('value', 'Unknown')} "
                    f"| {field.get('expected_value', 'Unknown')} "
                    f"| {field.get('table_name', 'Unknown')} |"
                )
            lines.append("")

        # 根因分析
        if self.root_cause:
            lines.append("## 5. 根因分析")
            lines.append("")
            lines.append(self.root_cause)
            lines.append("")

        # 修复建议
        if self.recommendations:
            lines.append("## 6. 修复建议")
            lines.append("")
            for i, rec in enumerate(self.recommendations, 1):
                lines.append(f"{i}. {rec}")
            lines.append("")

        return "\n".join(lines)
