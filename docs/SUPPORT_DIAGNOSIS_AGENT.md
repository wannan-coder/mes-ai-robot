# 技术支持诊断 Agent

`SupportDiagnosisAgent` 是技术支持诊断的新入口，内部通过 `DiagnosisRuntimeGraph` 编排 CaseBuilder、记忆加载、SQLite FTS 知识库、Graphify、日志检索、Houyi MCP Registry 和诊断汇总节点。旧的 `OnlineIssueTroubleshootingAgent` 继续作为兼容入口。

## 接口

```http
POST /api/support/diagnose
GET /api/support/diagnose/health
```

请求示例：

```json
{
  "message": "患者许欢提交重启订单报错，提示 Data too long for column clinical_situation",
  "source": "chat",
  "attachments": [],
  "options": {
    "allow_sql": false,
    "allow_log_search": false,
    "allow_deep_investigation": false
  }
}
```

## Runtime 流程

1. `CaseBuilder` 抽取时间窗口、业务 ID、traceId、错误类型、字段名等线索。
2. `DiagnosisStore` 加载最近诊断上下文，并按用户输入/实体检索相似 case，转换为 `DiagnosisMemory` evidence。
3. `HistoricalCaseRetriever` 优先查询 `KnowledgeStore` 的 SQLite FTS/BM25，失败时 fallback 到 `data/historical_cases` JSON 关键词打分。
4. `GraphRAGLocator` 调用 Graphify 内存索引定位候选代码，并返回一跳邻居、source files、matched keywords。
5. `LogSearchNode` 仅在 `allow_log_search=true` 时检索日志，结果进入 evidence 前会脱敏。
6. `HouyiSQLVerifier` 仅在 `allow_sql=true` 时执行受控 SQL 模板；HouyiTool 优先走 `MCPToolRegistry`，再 fallback 到环境变量 stdio adapter。
7. `DiagnosisSynthesizer` 聚合 evidence，输出摘要、置信度、缺失线索和下一步建议。
8. `DiagnosisStore` 持久化 case、evidence 和工具调用审计数据。

本地测试环境未安装 `langgraph` 时，`DiagnosisRuntimeGraph` 会使用同节点顺序 fallback；生产安装 `requirements.txt` 后使用 LangGraph `StateGraph`。

## SQLite 知识库与记忆

默认数据库：`data/diagnosis/diagnosis.db`。

配置项：

```text
DIAGNOSIS_DB_PATH=./data/diagnosis/diagnosis.db
KNOWLEDGE_DB_PATH=./data/diagnosis/diagnosis.db
```

当前 ingest 范围：`data/historical_cases/*.json`、人工整理的 Markdown 排障文档。启动 runtime 时会尝试将历史案例写入 `KnowledgeStore`；维护任务可调用 `KnowledgeIngestor.ingest_markdown_docs()` 或 `KnowledgeIngestor.ingest_file()` 写入 triage Markdown/Jira 摘要。

## MCP Registry

示例 `.mcp.json`：

```json
{
  "mcpServers": {
    "houyimcp": {
      "command": "C:/path/to/houyimcp.exe",
      "env": {
        "HOUYI_COOKIE": "${HOUYI_COOKIE}"
      },
      "tools": ["query_sql", "list_clusters"]
    }
  }
}
```

配置项：

```text
MCP_CONFIG_PATH=./.mcp.json
MCP_TOOL_TIMEOUT_SECONDS=30
```

不要提交真实 cookie/token。Health 接口只展示配置状态，不展示密钥。

## Graphify 图谱

- 当前业务代码图谱位于 `C:/Users/admin/workspace/AI-mes/code/graphify-out/graph.json`。
- `GraphifyTool` 优先读取 `GRAPHIFY_GRAPH_PATH`；未配置时优先查找 `code/graphify-out/graph.json`，再回退到工作区根目录或仓库目录下的 `graphify-out/graph.json`。
- 图谱基于 `code` 目录生成，当前包含 34387 个节点、117145 条边、936 个社区。
- Health 会检查关键节点：`DiagnosisRuntimeGraph`、`KnowledgeStore`、`MCPToolRegistry`、`GraphifyClient`、`SupportDiagnosisAgent`；缺失时返回 `stale`。
- 当前实现使用本地 `graph.json` + 内存索引，不依赖 Neo4j/FalkorDB。

## 日志检索

配置项：

```text
LOG_SEARCH_BASE_URL=
LOG_SEARCH_TOKEN=
LOG_SEARCH_INDEX=
LOG_SEARCH_TIME_FIELD=timestamp
LOG_SEARCH_TRACE_FIELD=traceId
```

默认不访问日志平台。`LogSearchTool` 通过 `LogSearchAdapter` 调用底层日志实现，当前内置通用 HTTP adapter；生产接入真实日志平台时只替换 adapter 请求/响应映射。开启后只读查询，返回的 message/raw 会脱敏手机号、身份证、token、cookie、长密钥。

## 安全默认值

- 默认不执行 Houyi SQL。
- 默认不访问日志平台。
- 默认不触发深度排查 skill。
- Houyi 仅允许 SQL 模板和表/字段白名单。
- Graphify / Houyi / 日志 / 持久化不可用时返回 evidence gap，不让主流程崩溃。

## 维护命令

```powershell
python -m unittest tests.test_support_diagnosis_mvp
python -m unittest discover tests
python scripts/support_diagnosis_readiness.py
python -c "from api.main import app; print(app.title)"
graphify update C:/Users/admin/workspace/AI-mes/code
```
