from __future__ import annotations

import os
from typing import Any

from mcp_local.mcp_client import MCPClient


class MCPStdioToolAdapter:
    """Lazy stdio MCP adapter for service-owned tool calls."""

    def __init__(self, command: str, env: dict[str, str] | None = None) -> None:
        self.command = command
        self.env = env or {}
        self._client: MCPClient | None = None

    async def _get_client(self) -> MCPClient:
        if self._client is None:
            client = MCPClient(command=self.command, env=self.env)
            await client.connect()
            self._client = client
        return self._client

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        client = await self._get_client()
        return await client.call_tool(name, arguments or {})

    async def close(self) -> None:
        if self._client is not None:
            await self._client.disconnect()
            self._client = None


def create_houyi_mcp_adapter_from_env() -> MCPStdioToolAdapter | None:
    command = os.getenv("HOUYI_MCP_COMMAND", "").strip()
    if not command:
        return None

    env = {}
    cookie = os.getenv("HOUYI_COOKIE", "").strip()
    if cookie:
        env["HOUYI_COOKIE"] = cookie
    return MCPStdioToolAdapter(command=command, env=env)
