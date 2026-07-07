from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from agents.support_diagnosis import SupportDiagnosisAgent
from models.support_diagnosis_models import DiagnosisResponse, DiagnosisStreamEvent, SupportDiagnosisRequest
from services.diagnosis_runtime_graph import DiagnosisRuntimeGraph
from services.diagnosis_store import DiagnosisStore
from services.knowledge_store import KnowledgeStore
from services.llm_summarizer import OpenAICompatibleChatClient
from tools.elasticsearch_cli_adapter import create_elasticsearch_cli_adapter_from_env
from tools.graphify_tool import create_graphify_tool
from tools.houyi_cli_adapter import create_houyi_cli_client_from_env
from tools.log_search import LogSearchTool
from tools.mcp_tool_registry import MCPToolRegistry

router = APIRouter(prefix="/api/support", tags=["support-diagnosis"])


@router.post("/diagnose", response_model=DiagnosisResponse)
async def diagnose(request: SupportDiagnosisRequest) -> DiagnosisResponse:
    return await SupportDiagnosisAgent().diagnose(request)


def encode_sse(event: DiagnosisStreamEvent) -> str:
    return f"event: {event.event}\ndata: {event.model_dump_json()}\n\n"


@router.post("/diagnose/stream")
async def diagnose_stream(request: SupportDiagnosisRequest) -> StreamingResponse:
    async def event_generator():
        async for event in DiagnosisRuntimeGraph().run_stream(request):
            yield encode_sse(event)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@router.get("/diagnose/health")
async def diagnose_health() -> dict[str, Any]:
    diagnosis_store = DiagnosisStore()
    knowledge_store = KnowledgeStore()
    runtime_graph = DiagnosisRuntimeGraph(auto_ingest=False)
    graphify_tool = create_graphify_tool()
    graph_path = Path(os.getenv("GRAPHIFY_GRAPH_PATH") or graphify_tool.graph_path)
    graphify_health = graphify_tool.check_required_nodes()
    log_tool = LogSearchTool()
    mcp_registry = MCPToolRegistry()
    mcp_health = mcp_registry.health()
    await mcp_registry.close()

    llm_client = OpenAICompatibleChatClient()
    houyi_cli = create_houyi_cli_client_from_env()
    es_adapter = create_elasticsearch_cli_adapter_from_env()
    es_profile = getattr(es_adapter, "profile", None) if es_adapter else None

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
        "runtime": {
            "backend": runtime_graph.backend,
            "langgraph_available": runtime_graph.backend == "langgraph",
        },
        "llm": {
            "configured": llm_client.configured,
            "base_url_configured": bool(os.getenv("OPENAI_BASE_URL")),
            "model_configured": bool(os.getenv("MODEL_NAME")),
        },
        "houyi_cli": {
            "configured": houyi_cli is not None and houyi_cli.configured,
            "cli_exists": Path(os.getenv("HOUYI_CLI_PATH", "")).exists() if os.getenv("HOUYI_CLI_PATH") else False,
            "instance_configured": bool(os.getenv("HOUYI_INSTANCE_NAME")),
            "db_configured": bool(os.getenv("HOUYI_DB_NAME")),
            "auto_enabled": os.getenv("HOUYI_AUTO_ENABLED", "true").lower() in {"1", "true", "yes", "on"},
        },
        "elasticsearch_cli": {
            "configured": es_adapter is not None and es_adapter.configured,
            "cli_exists": Path(os.getenv("ES_CLI_PATH", "")).exists() if os.getenv("ES_CLI_PATH") else False,
            "instance_configured": bool(os.getenv("ES_CLI_INSTANCE")),
            "profile_discovered": es_profile is not None,
            "profile": es_profile.__dict__ if es_profile else None,
            "auto_enabled": os.getenv("LOG_SEARCH_AUTO_ENABLED", "true").lower() in {"1", "true", "yes", "on"},
        },
        "graphify": {
            "configured": bool(graph_path),
            "graph_exists": graph_path.exists(),
            **graphify_health,
        },
        "mcp_registry": {
            "configured_servers": sorted(mcp_health.keys()),
            "servers": mcp_health,
        },
        "log_search": {
            "configured": log_tool.configured,
            "adapter": type(log_tool.adapter).__name__,
            "base_url_configured": bool(os.getenv("LOG_SEARCH_BASE_URL")),
            "index_configured": bool(os.getenv("LOG_SEARCH_INDEX")),
        },
        "security_defaults": {
            "sql_default_enabled": os.getenv("HOUYI_AUTO_ENABLED", "true").lower() in {"1", "true", "yes", "on"},
            "log_search_default_enabled": os.getenv("LOG_SEARCH_AUTO_ENABLED", "true").lower() in {"1", "true", "yes", "on"},
            "secrets_exposed": False,
        },
    }

