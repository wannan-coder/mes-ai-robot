# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Multi-agent intelligent customer service system for financial/e-commerce scenarios, built with LangGraph + FastAPI. A Supervisor agent routes user requests to specialized sub-agents via a StateGraph, with all responses passing through a compliance checker before synthesis.

## Commands

```bash
# Install dependencies
pip install -r requirements.txt

# Configure environment
cp .env.example .env
# Edit .env — OPENAI_API_KEY is required, OPENAI_BASE_URL for non-OpenAI providers

# Run the server
python -m api.main
# Access Swagger UI at http://localhost:8000/docs

# Docker
docker build -t smart-cs-python .
docker run -p 8000:8000 --env-file .env smart-cs-python

# Test a chat request
curl -X POST http://localhost:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"user_id": "user_001", "message": "理财产品A的收益率是多少？"}'
```

No test framework is currently set up.

## Architecture

### Agent Orchestration (LangGraph StateGraph)

The core graph is built in `agents/supervisor.py` via `create_supervisor_graph()`. The flow is:

```
supervisor_route ──conditional──> knowledge_rag ──> compliance_check ──> synthesize ──> END
                           ├──> ticket_handler ──> compliance_check
                           ├──> logistics_handler ──> compliance_check
                           └──> compliance_check ──> synthesize
```

- **AgentState** (TypedDict): messages, user_id, session_id, intent, sub_results, compliance_passed, final_response, current_agent, retry_count
- Sub-agents each implement a `process(state) -> state` method that reads `state["messages"]` and writes to `state["sub_results"][agent_name]`
- All sub-agent outputs flow through `compliance_check` before `synthesize` assembles the final response
- LangGraph `MemorySaver` provides checkpointing for session recovery

### Agent Roles

| Agent | File | Purpose |
|-------|------|---------|
| SupervisorNode | `agents/supervisor.py` | Route decision + result synthesis |
| IntentRouterAgent | `agents/intent_router.py` | LLM-based intent classification (used internally but routing is done by SupervisorNode directly) |
| KnowledgeRAGAgent | `agents/knowledge_rag.py` | 5-step RAG: query rewrite → FAISS retrieval (Top-5) → LLM rerank (Top-3) → context injection → generate |
| TicketHandlerAgent | `agents/ticket_handler.py` | Ticket CRUD via in-memory TicketStore (stub) |
| ComplianceCheckerAgent | `agents/compliance_checker.py` | Two-phase: rule engine (<2ms) then LLM deep check (~600ms); high/critical risks short-circuit |
| LogisticsHandlerAgent | `agents/logistics_handler.py` | Calls ls-wb-logistics MCP tools for waybill/express queries |

### Three-Layer Memory

| Layer | File | Storage | TTL |
|-------|------|---------|-----|
| Working | `memory/working_memory.py` | In-process dict (thread-safe) | Per-request |
| Short-term | `memory/short_term.py` | Redis (aioredis) with in-memory fallback | 30 min default |
| Long-term | `memory/long_term.py` | FAISS IndexFlatIP + metadata JSON | Persistent |

- `LongTermMemory._simple_embedding()` is a **demo stub** using hash-seeded random vectors — production must swap to real embeddings
- `ShortTermMemory` gracefully falls back to in-memory dict when Redis is unavailable
- `WorkingMemory.export_for_persistence()` bridges working → short/long term

### MCP Tool Protocol

- `mcp/mcp_server.py`: Local tool registry with JSON-RPC 2.0 handler. Tools: `order_query`, `knowledge_search`, `ticket_create`, `risk_check`, plus logistics stubs
- `mcp/mcp_client.py`: Connects to external MCP servers via stdio (e.g., ls-wb-logistics). Uses delayed imports to avoid name collision with local `mcp/` package
- External tools are registered as proxies via `register_external_tools()` — calls are forwarded to the external server
- `api/main.py` connects to external MCP during app lifespan; falls back to stub tools on connection failure

### Tracing

`tracing/otel_config.py` provides:
- `init_tracer()`: Sets up OpenTelemetry with console or OTLP exporter
- `@trace_agent_call(agent_name)`: Decorator that creates spans for every agent method, recording duration, success, and result keys
- `AgentMetrics`: Aggregates call counts, avg duration, error rates per agent

### Key State Flow in `api/main.py`

1. `POST /api/chat` → save user message to ShortTermMemory
2. Build `initial_state` with HumanMessage, invoke compiled graph
3. Graph executes: supervisor_route → sub-agent → compliance_check → synthesize
4. Save assistant response to ShortTermMemory, return ChatResponse

## Environment Variables

See `.env.example` for full list. Critical ones:
- `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `MODEL_NAME` — LLM provider config
- `REDIS_URL` — Short-term memory (defaults to `redis://localhost:6379/0`)
- `LS_WB_MCP_COMMAND` / `LS_WB_JWT_TOKEN` — External logistics MCP server

## Known Gaps (from spec/)

- `order_query` MCP tool exists but no `OrderHandlerAgent` consumes it (see `spec/订单查询业务场景.md`)
- WeChat integration is designed but not yet implemented (see `spec/wechat-integration/spec.md`)

### Support Diagnosis Agent

新增 `SupportDiagnosisAgent` 作为技术支持诊断入口，主要文件：

- `agents/support_diagnosis.py`: Agent facade 与 Markdown 渲染
- `services/diagnosis_runtime.py`: 诊断 runtime 编排
- `models/support_diagnosis_models.py`: 请求、case、evidence、响应模型
- `data/historical_cases/`: 本地历史案例卡
- `api/support.py`: `/api/support/diagnose` router

安全约束：默认不执行 Houyi SQL、不访问日志平台、不触发深度排查。外部工具不可用时返回 evidence gap。

局部测试：

```bash
python -m unittest tests.test_support_diagnosis_mvp
python -m unittest discover tests
```

### Support Diagnosis RuntimeGraph

Support diagnosis is now orchestrated by `services/diagnosis_runtime_graph.py`. It uses LangGraph `StateGraph` when installed, with a same-node sequential fallback for local test environments. The graph nodes are case build, memory load, SQLite FTS knowledge retrieval, Graphify locate, log search, Houyi verify, synthesize, and persistence.

Key files:
- `services/diagnosis_store.py`: SQLite case/evidence/tool-call audit store
- `services/knowledge_store.py`: SQLite FTS knowledge store
- `tools/mcp_tool_registry.py`: generic MCP server/tool registry
- `tools/graphify_client.py`: indexed Graphify graph.json client
- `tools/log_search.py`: read-only log search wrapper with sanitization

Run `python -m unittest discover tests` after changes.
