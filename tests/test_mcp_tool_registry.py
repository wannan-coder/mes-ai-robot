from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from tools.mcp_config import MCPConfigLoader
from tools.mcp_tool_registry import MCPToolRegistry


class FakeAdapter:
    def __init__(self, config):
        self.config = config
        self.calls = []

    async def call_tool(self, name, arguments=None):
        self.calls.append((name, arguments or {}))
        return {"tool": name, "env": self.config.env, "arguments": arguments or {}}

    async def close(self):
        pass


class MCPToolRegistryTest(unittest.IsolatedAsyncioTestCase):
    async def test_config_expands_env_and_calls_allowed_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["UNIT_COOKIE"] = "secret-cookie"
            config_path = Path(tmp) / ".mcp.json"
            config_path.write_text(json.dumps({
                "mcpServers": {
                    "houyimcp": {
                        "command": "houyi.exe",
                        "env": {"HOUYI_COOKIE": "${UNIT_COOKIE}"},
                        "tools": ["query_sql"],
                    }
                }
            }), encoding="utf-8")
            loader = MCPConfigLoader(config_path)
            registry = MCPToolRegistry(loader, adapter_factory=lambda config: FakeAdapter(config), timeout_seconds=1)

            result = await registry.call("houyimcp.query_sql", {"sql_content": "SELECT 1"})

            self.assertEqual("query_sql", result["tool"])
            self.assertEqual("secret-cookie", result["env"]["HOUYI_COOKIE"])

    async def test_non_whitelisted_tool_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = Path(tmp) / ".mcp.json"
            config_path.write_text(json.dumps({
                "mcpServers": {"houyimcp": {"command": "houyi.exe", "tools": ["query_sql"]}}
            }), encoding="utf-8")
            registry = MCPToolRegistry(MCPConfigLoader(config_path), adapter_factory=lambda config: FakeAdapter(config), timeout_seconds=1)

            with self.assertRaises(PermissionError):
                await registry.call("houyimcp.drop_database", {})


if __name__ == "__main__":
    unittest.main()
