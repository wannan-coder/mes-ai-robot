from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api.support import diagnose_health


REQUIRED_GRAPHIFY_STATUS = {"ok"}


def build_readiness(health: dict[str, Any]) -> dict[str, Any]:
    runtime_backend = health.get("runtime", {}).get("backend")
    graphify_status = health.get("graphify", {}).get("status")
    required = {
        "runtime_backend_known": runtime_backend in {"langgraph", "sequential"},
        "graphify_graph_ready": graphify_status in REQUIRED_GRAPHIFY_STATUS,
        "secrets_not_exposed": health.get("security_defaults", {}).get("secrets_exposed") is False,
    }
    optional = {
        "langgraph_available": health.get("runtime", {}).get("langgraph_available") is True,
        "log_search_configured": health.get("log_search", {}).get("configured") is True,
        "mcp_servers_configured": bool(health.get("mcp_registry", {}).get("configured_servers")),
    }
    status = "ok" if all(required.values()) else "degraded"
    return {
        "status": status,
        "required": required,
        "optional": optional,
        "runtime": health.get("runtime", {}),
        "graphify": health.get("graphify", {}),
        "log_search": health.get("log_search", {}),
        "mcp_registry": health.get("mcp_registry", {}),
    }


async def collect_readiness() -> dict[str, Any]:
    return build_readiness(await diagnose_health())


def main() -> int:
    readiness = asyncio.run(collect_readiness())
    print(json.dumps(readiness, ensure_ascii=False, indent=2))
    return 0 if readiness["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())