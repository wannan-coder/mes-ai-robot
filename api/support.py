from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter

from agents.support_diagnosis import SupportDiagnosisAgent
from models.support_diagnosis_models import DiagnosisResponse, SupportDiagnosisRequest
from services.diagnosis_store import DiagnosisStore
from services.knowledge_store import KnowledgeStore
from tools.graphify_tool import create_graphify_tool
from tools.log_search import LogSearchTool
from tools.mcp_tool_registry import MCPToolRegistry

router = APIRouter(prefix="/api/support", tags=["support-diagnosis"])


@router.post("/diagnose", response_model=DiagnosisResponse)
async def diagnose(request: SupportDiagnosisRequest) -> DiagnosisResponse:
    return await SupportDiagnosisAgent().diagnose(request)


@router.get("/diagnose/health")
async def diagnose_health() -> dict[str, Any]:
    diagnosis_store = DiagnosisStore()
    knowledge_store = KnowledgeStore()
    graph_path = Path(os.getenv("GRAPHIFY_GRAPH_PATH") or create_graphify_tool().graph_path)
    log_tool = LogSearchTool()
    mcp_registry = MCPToolRegistry()
    mcp_health = mcp_registry.health()
    await mcp_registry.close()
    return {
        "status": "ok",
        "diagnosis_store": {
            "configured": True,
            "db_path_configured": bool(os.getenv("DIAGNOSIS_DB_PATH")),
            "exists": diagnosis_store.db_path.exists(),
        },
        "knowledge_store": {
            "configured": True,
            "db_path_configured": bool(os.getenv("KNOWLEDGE_DB_PATH") or os.getenv("DIAGNOSIS_DB_PATH")),
            "exists": knowledge_store.db_path.exists(),
        },
        "graphify": {
            "configured": bool(graph_path),
            "graph_exists": graph_path.exists(),
        },
        "mcp_registry": {
            "configured_servers": sorted(mcp_health.keys()),
            "servers": mcp_health,
        },
        "log_search": {
            "configured": log_tool.configured,
            "base_url_configured": bool(os.getenv("LOG_SEARCH_BASE_URL")),
            "index_configured": bool(os.getenv("LOG_SEARCH_INDEX")),
        },
        "security_defaults": {
            "sql_default_enabled": False,
            "log_search_default_enabled": False,
            "secrets_exposed": False,
        },
    }
