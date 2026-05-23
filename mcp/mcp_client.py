"""
MCP客户端 — 连接外部MCP服务器
通过stdio协议与外部MCP工具进程通信，实现工具发现和调用代理。

注意：使用延迟导入避免与本地mcp包名冲突。
"""

from __future__ import annotations

import json
import os
from typing import Any


class MCPClient:
    """
    MCP客户端，用于连接外部MCP服务器。

    支持通过stdio协议与MCP服务器进程通信：
    1. 启动子进程连接MCP服务器
    2. 发现可用工具 (tools/list)
    3. 调用工具 (tools/call)
    """

    def __init__(self, command: str, env: dict[str, str] | None = None):
        self._command = command
        self._env = env or {}
        self._session = None
        self._tools_cache: list[dict] = []
        self._stdio_context = None
        self._session_context = None

    async def connect(self) -> None:
        """建立与MCP服务器的连接"""
        import importlib

        _mcp_client_stdio = importlib.import_module("mcp.client.stdio")
        stdio_client = _mcp_client_stdio.stdio_client

        _mcp_module = importlib.import_module("mcp")
        ClientSession = _mcp_module.ClientSession
        StdioServerParameters = _mcp_module.StdioServerParameters

        merged_env = {**os.environ, **self._env}

        server_params = StdioServerParameters(
            command=self._command,
            env=merged_env if self._env else None,
        )

        self._stdio_context = stdio_client(server_params)
        read_stream, write_stream = await self._stdio_context.__aenter__()

        self._session_context = ClientSession(read_stream, write_stream)
        self._session = await self._session_context.__aenter__()

        await self._session.initialize()

        result = await self._session.list_tools()
        self._tools_cache = [
            {
                "name": tool.name,
                "description": tool.description or "",
                "inputSchema": tool.inputSchema if hasattr(tool, "inputSchema") else {},
            }
            for tool in result.tools
        ]

    async def disconnect(self) -> None:
        """断开与MCP服务器的连接"""
        if self._session_context:
            await self._session_context.__aexit__(None, None, None)
            self._session_context = None
        if self._stdio_context:
            await self._stdio_context.__aexit__(None, None, None)
            self._stdio_context = None
        self._session = None

    def list_tools(self) -> list[dict]:
        """获取MCP服务器提供的工具列表"""
        return self._tools_cache

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        """
        调用MCP服务器上的工具。

        Args:
            name: 工具名称
            arguments: 工具参数

        Returns:
            工具调用结果
        """
        if self._session is None:
            raise RuntimeError("MCP客户端未连接，请先调用 connect()")

        result = await self._session.call_tool(name, arguments or {})

        if result.isError:
            error_text = ""
            for content in result.content:
                if hasattr(content, "text"):
                    error_text += content.text
            raise RuntimeError(f"工具调用失败 [{name}]: {error_text}")

        if len(result.content) == 1 and hasattr(result.content[0], "text"):
            try:
                return json.loads(result.content[0].text)
            except (json.JSONDecodeError, TypeError):
                return result.content[0].text

        return [
            content.text if hasattr(content, "text") else str(content)
            for content in result.content
        ]

    async def call_tool_safe(self, name: str, arguments: dict[str, Any] | None = None) -> dict:
        """
        安全调用工具，捕获异常并返回统一结构。

        Returns:
            {"success": bool, "result": Any, "error": str | None}
        """
        try:
            result = await self.call_tool(name, arguments)
            return {"success": True, "result": result, "error": None}
        except Exception as e:
            return {"success": False, "result": None, "error": str(e)}


async def create_mcp_client(command: str, env: dict[str, str] | None = None) -> MCPClient:
    """便捷函数：创建并连接MCP客户端"""
    client = MCPClient(command=command, env=env)
    await client.connect()
    return client
