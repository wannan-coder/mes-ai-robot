"""
Serena 代码语义分析工具 - 用于问题分析中的代码深度理解

通过 Serena MCP（基于 Java LSP）提供精确的代码分析能力：
- 查找符号定义（类、方法、字段）
- 查找符号引用位置
- 获取调用层级
- 分析方法逻辑
"""

from __future__ import annotations

import os
from typing import Any


class SerenaTool:
    """Serena 代码语义分析工具

    提供基于 Java LSP 的精确代码分析能力，用于：
    - 定位类/方法/字段的定义位置
    - 追踪调用链（谁调用了它、它调用了谁）
    - 分析方法内部逻辑

    注意：Serena 需要远程 MCP 服务支持，通过环境变量配置连接。
    """

    def __init__(
        self,
        mcp_tools: dict[str, Any] | None = None,
        project_path: str | None = None,
    ):
        """
        初始化 Serena 工具。

        Args:
            mcp_tools: MCP 工具函数字典（由 Agent 注入）
            project_path: 项目根路径（用于定位源码）
        """
        self._mcp_tools = mcp_tools
        self.project_path = project_path or os.getenv(
            "SERENA_PROJECT_PATH",
            "D:/gitlab/mes-ai-coding/code/ls-wb"
        )

    def set_mcp_tools(self, mcp_tools: dict[str, Any]) -> None:
        """设置 MCP 工具引用"""
        self._mcp_tools = mcp_tools

    async def _call_serena(self, tool_name: str, params: dict) -> dict:
        """调用 Serena MCP 工具"""
        if not self._mcp_tools:
            return {
                "success": False,
                "error": "Serena MCP tools not configured",
                "data": None,
            }

        # Serena MCP 工具名称前缀
        full_tool_name = f"mcp__serena__{tool_name}"

        if full_tool_name not in self._mcp_tools:
            # 尝试不带前缀
            if tool_name in self._mcp_tools:
                full_tool_name = tool_name
            else:
                return {
                    "success": False,
                    "error": f"Tool '{tool_name}' not found in Serena MCP",
                    "data": None,
                }

        try:
            result = await self._mcp_tools[full_tool_name](**params)
            return {
                "success": True,
                "error": None,
                "data": result,
            }
        except Exception as e:
            return {
                "success": False,
                "error": str(e),
                "data": None,
            }

    async def find_symbol(self, symbol_name: str) -> dict:
        """
        查找符号定义（类、方法、字段）。

        Args:
            symbol_name: 符号名称（如 "PrintLabelsServiceImpl" 或 "getInnerLabels"）

        Returns:
            {
                "success": bool,
                "symbol": {
                    "name": str,
                    "kind": str,  # class, method, field
                    "file_path": str,
                    "line": int,
                    "signature": str | None,
                },
                "error": str | None,
            }

        Example:
            >>> tool.find_symbol("PrintLabelsServiceImpl")
            {'success': True, 'symbol': {'name': 'PrintLabelsServiceImpl', 'kind': 'class', 'file_path': '...'}}
        """
        result = await self._call_serena("find_symbol", {"query": symbol_name})

        if not result["success"]:
            return result

        data = result["data"]
        if isinstance(data, dict):
            return {
                "success": True,
                "symbol": {
                    "name": data.get("name", symbol_name),
                    "kind": data.get("kind", "unknown"),
                    "file_path": data.get("file_path") or data.get("uri", ""),
                    "line": data.get("line") or data.get("range", {}).get("start", {}).get("line", 0),
                    "signature": data.get("signature"),
                },
                "error": None,
            }

        return {
            "success": True,
            "symbol": {
                "name": symbol_name,
                "kind": "unknown",
                "file_path": "",
                "line": 0,
                "signature": None,
            },
            "error": None,
        }

    async def find_references(self, symbol_name: str) -> dict:
        """
        查找符号引用位置。

        Args:
            symbol_name: 符号名称

        Returns:
            {
                "success": bool,
                "references": list[{
                    "file_path": str,
                    "line": int,
                    "column": int,
                    "preview": str,
                }],
                "count": int,
                "error": str | None,
            }

        Example:
            >>> tool.find_references("getDiaphragmDtoInfoV1")
            {'success': True, 'references': [...], 'count': 5}
        """
        result = await self._call_serena("find_references", {"query": symbol_name})

        if not result["success"]:
            return {
                "success": False,
                "references": [],
                "count": 0,
                "error": result["error"],
            }

        data = result["data"]
        references = []

        if isinstance(data, list):
            for ref in data:
                references.append({
                    "file_path": ref.get("file_path") or ref.get("uri", ""),
                    "line": ref.get("line") or ref.get("range", {}).get("start", {}).get("line", 0),
                    "column": ref.get("column") or ref.get("range", {}).get("start", {}).get("character", 0),
                    "preview": ref.get("preview", ""),
                })
        elif isinstance(data, dict) and "references" in data:
            for ref in data["references"]:
                references.append({
                    "file_path": ref.get("file_path", ""),
                    "line": ref.get("line", 0),
                    "column": ref.get("column", 0),
                    "preview": ref.get("preview", ""),
                })

        return {
            "success": True,
            "references": references,
            "count": len(references),
            "error": None,
        }

    async def get_call_hierarchy(
        self,
        method_name: str,
        direction: str = "incoming",
    ) -> dict:
        """
        获取调用层级。

        Args:
            method_name: 方法名称
            direction: "incoming" (调用者) 或 "outgoing" (被调用)

        Returns:
            {
                "success": bool,
                "hierarchy": list[{
                    "name": str,
                    "file_path": str,
                    "line": int,
                    "kind": str,
                }],
                "direction": str,
                "error": str | None,
            }

        Example:
            >>> tool.get_call_hierarchy("getInnerLabels", "outgoing")
            {'success': True, 'hierarchy': [{'name': 'getDiaphragmDtoInfoV1', ...}], 'direction': 'outgoing'}
        """
        result = await self._call_serena(
            "call_hierarchy",
            {
                "query": method_name,
                "direction": direction,
            }
        )

        if not result["success"]:
            return {
                "success": False,
                "hierarchy": [],
                "direction": direction,
                "error": result["error"],
            }

        data = result["data"]
        hierarchy = []

        if isinstance(data, list):
            for item in data:
                hierarchy.append({
                    "name": item.get("name", ""),
                    "file_path": item.get("file_path") or item.get("uri", ""),
                    "line": item.get("line") or item.get("range", {}).get("start", {}).get("line", 0),
                    "kind": item.get("kind", "method"),
                })
        elif isinstance(data, dict) and "hierarchy" in data:
            for item in data["hierarchy"]:
                hierarchy.append({
                    "name": item.get("name", ""),
                    "file_path": item.get("file_path", ""),
                    "line": item.get("line", 0),
                    "kind": item.get("kind", "method"),
                })

        return {
            "success": True,
            "hierarchy": hierarchy,
            "direction": direction,
            "error": None,
        }

    async def analyze_method_logic(
        self,
        file_path: str,
        method_name: str,
    ) -> dict:
        """
        分析方法内部逻辑。

        Args:
            file_path: 源文件路径
            method_name: 方法名称

        Returns:
            {
                "success": bool,
                "analysis": {
                    "file_path": str,
                    "method_name": str,
                    "start_line": int,
                    "end_line": int,
                    "branches": list,  # 条件分支
                    "loops": list,     # 循环
                    "exceptions": list,  # 异常处理
                    "returns": list,   # 返回语句
                    "calls": list,     # 方法调用
                },
                "error": str | None,
            }

        Example:
            >>> tool.analyze_method_logic("PrintLabelsServiceImpl.java", "getInnerLabels")
            {'success': True, 'analysis': {'branches': [...], 'calls': [...]}}
        """
        result = await self._call_serena(
            "analyze_method",
            {
                "file_path": file_path,
                "method_name": method_name,
            }
        )

        if not result["success"]:
            return {
                "success": False,
                "analysis": None,
                "error": result["error"],
            }

        data = result["data"]

        return {
            "success": True,
            "analysis": {
                "file_path": file_path,
                "method_name": method_name,
                "start_line": data.get("start_line", 0),
                "end_line": data.get("end_line", 0),
                "branches": data.get("branches", []),
                "loops": data.get("loops", []),
                "exceptions": data.get("exceptions", []),
                "returns": data.get("returns", []),
                "calls": data.get("calls", []),
            },
            "error": None,
        }

    async def goto_definition(
        self,
        file_path: str,
        line: int,
        column: int,
    ) -> dict:
        """
        跳转到定义位置。

        Args:
            file_path: 源文件路径
            line: 行号
            column: 列号

        Returns:
            定义位置信息
        """
        result = await self._call_serena(
            "goto_definition",
            {
                "file_path": file_path,
                "line": line,
                "column": column,
            }
        )

        if not result["success"]:
            return result

        data = result["data"]
        return {
            "success": True,
            "definition": {
                "file_path": data.get("file_path") or data.get("uri", ""),
                "line": data.get("line") or data.get("range", {}).get("start", {}).get("line", 0),
                "column": data.get("column") or data.get("range", {}).get("start", {}).get("character", 0),
            },
            "error": None,
        }

    async def hover(
        self,
        file_path: str,
        line: int,
        column: int,
    ) -> dict:
        """
        获取符号文档。

        Args:
            file_path: 源文件路径
            line: 行号
            column: 列号

        Returns:
            符号文档（Javadoc 等）
        """
        result = await self._call_serena(
            "hover",
            {
                "file_path": file_path,
                "line": line,
                "column": column,
            }
        )

        if not result["success"]:
            return result

        data = result["data"]
        return {
            "success": True,
            "hover": {
                "contents": data.get("contents", ""),
                "range": data.get("range"),
            },
            "error": None,
        }


def create_serena_tool(
    mcp_tools: dict[str, Any] | None = None,
    project_path: str | None = None,
) -> SerenaTool:
    """创建 Serena 工具实例"""
    return SerenaTool(mcp_tools, project_path)