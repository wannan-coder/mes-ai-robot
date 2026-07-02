from __future__ import annotations

import asyncio
import os
import time
from typing import Any, Callable

from tools.mcp_config import MCPConfigLoader, MCPServerConfig
from tools.mcp_stdio_adapter import MCPStdioToolAdapter
from tools.sanitizer import sanitize_text


AdapterFactory = Callable[[MCPServerConfig], MCPStdioToolAdapter]


class MCPToolRegistry:
    """Unified MCP registry used by diagnosis tools."""

    def __init__(
        self,
        config_loader: MCPConfigLoader | None = None,
        adapter_factory: AdapterFactory | None = None,
        timeout_seconds: float | None = None,
        audit_store: Any | None = None,
    ) -> None:
        self.config_loader = config_loader or MCPConfigLoader()
        self.adapter_factory = adapter_factory or self._default_adapter_factory
        self.timeout_seconds = timeout_seconds or float(os.getenv("MCP_TOOL_TIMEOUT_SECONDS", "30"))
        self.audit_store = audit_store
        self._configs: dict[str, MCPServerConfig] | None = None
        self._adapters: dict[str, MCPStdioToolAdapter] = {}

    def list_servers(self) -> dict[str, MCPServerConfig]:
        if self._configs is None:
            self._configs = self.config_loader.load()
        return self._configs

    async def call(self, tool_ref: str, arguments: dict[str, Any] | None = None, case_id: str | None = None) -> Any:
        start = time.perf_counter()
        try:
            server_name, tool_name = self._split_tool_ref(tool_ref)
            config = self.list_servers().get(server_name)
            if not config:
                raise ValueError(f"MCP server not configured: {server_name}")
            if config.tools and tool_name not in config.tools:
                self._audit(tool_ref, False, False, start, "tool not allowed", case_id)
                raise PermissionError(f"MCP tool not allowed: {tool_ref}")
            adapter = self._adapters.get(server_name)
            if adapter is None:
                adapter = self.adapter_factory(config)
                self._adapters[server_name] = adapter
            result = await asyncio.wait_for(adapter.call_tool(tool_name, arguments or {}), timeout=self.timeout_seconds)
            self._audit(tool_ref, True, True, start, None, case_id)
            return result
        except Exception as exc:
            if not isinstance(exc, PermissionError):
                self._audit(tool_ref, True, False, start, str(exc), case_id)
            raise

    async def close(self) -> None:
        for adapter in self._adapters.values():
            await adapter.close()
        self._adapters.clear()

    def health(self) -> dict[str, Any]:
        return {
            name: {
                "configured": bool(config.command),
                "tools": config.tools,
            }
            for name, config in self.list_servers().items()
        }

    def _split_tool_ref(self, tool_ref: str) -> tuple[str, str]:
        if "." not in tool_ref:
            raise ValueError("MCP tool reference must be '<server>.<tool>'")
        server_name, tool_name = tool_ref.split(".", 1)
        return server_name, tool_name

    def _default_adapter_factory(self, config: MCPServerConfig) -> MCPStdioToolAdapter:
        return MCPStdioToolAdapter(command=config.command, env=config.env)

    def _audit(
        self,
        tool_name: str,
        allowed: bool,
        success: bool,
        started_at: float,
        error: str | None,
        case_id: str | None,
    ) -> None:
        if self.audit_store is None:
            return
        duration_ms = int((time.perf_counter() - started_at) * 1000)
        try:
            self.audit_store.save_tool_call(
                tool_name=tool_name,
                allowed=allowed,
                success=success,
                duration_ms=duration_ms,
                error=sanitize_text(error or "") if error else None,
                case_id=case_id,
            )
        except Exception:
            pass
