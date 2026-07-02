from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class MCPServerConfig:
    name: str
    command: str
    env: dict[str, str]
    tools: list[str]


class MCPConfigLoader:
    def __init__(self, config_path: str | Path | None = None) -> None:
        self.config_path = Path(config_path or os.getenv("MCP_CONFIG_PATH") or ".mcp.json")

    def load(self) -> dict[str, MCPServerConfig]:
        if not self.config_path.exists():
            return {}
        data = json.loads(self.config_path.read_text(encoding="utf-8-sig"))
        servers = data.get("mcpServers", {})
        return {
            name: MCPServerConfig(
                name=name,
                command=str(config.get("command", "")),
                env={key: self._expand_env(str(value)) for key, value in config.get("env", {}).items()},
                tools=list(config.get("tools", [])),
            )
            for name, config in servers.items()
            if isinstance(config, dict) and config.get("command")
        }

    def _expand_env(self, value: str) -> str:
        pattern = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
        return pattern.sub(lambda match: os.getenv(match.group(1), ""), value)
