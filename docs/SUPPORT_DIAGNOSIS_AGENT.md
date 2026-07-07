# 技术支持诊断 Agent

`SupportDiagnosisAgent` 是 MES 技术支持诊断的新入口，内部通过 `DiagnosisRuntimeGraph` 编排 CaseBuilder、诊断记忆、SQLite FTS 知识库、Graphify、日志检索、Houyi MCP Registry 和诊断汇总节点。旧的 `OnlineIssueTroubleshootingAgent` 继续作为兼容入口。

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

## 新版和旧版有什么区别

旧版 `OnlineIssueTroubleshootingAgent` 更像“工具调用型排查”：从一句话里提取线索，规划工具，再生成一份报告。它能做只读排查，但诊断过程本身沉淀较弱。

新版 `SupportDiagnosisAgent + DiagnosisRuntimeGraph` 更像“诊断档案型排查”：先把问题构造成 `InvestigationCase`，再逐步收集 evidence，最后把 case、evidence、tool_call 持久化。下一次遇到相似问题时，可以从诊断记忆和知识库中召回历史线索。

| 维度 | 旧版线上排查 | 新版诊断 Agent |
|------|--------------|----------------|
| 入口 | `/api/chat` 路由到 `OnlineIssueTroubleshootingAgent` | `/api/support/diagnose` |
| 流程 | 抽线索 -> 规划工具 -> 生成报告 | 构造 case -> 收集 evidence -> 诊断汇总 -> 持久化 |
| 记忆 | 主要是单次请求上下文 | SQLite 持久化 case/evidence/tool_call |
| 知识库 | JSON 和关键词逻辑为主 | SQLite FTS5/BM25 + JSON/Markdown ingest |
| 代码定位 | 旧 CodeSearch/Graphify 能力分散 | Graphify 作为 runtime 节点统一输出 graph evidence |
| 日志/Houyi | 设计上预留或缺口报告 | 已有 adapter、MCP Registry、模板白名单，默认关闭 |
| 失败策略 | 容易退回缺口说明 | 工具失败转 gap evidence，主流程继续 |

## Runtime 流程

1. `CaseBuilder` 抽取时间窗口、业务 ID、traceId、错误类型、字段名等线索。
2. `minimum_clue_gate` 判断线索是否严重不足；不足时返回 `need_more_info`。
3. `DiagnosisStore` 加载最近诊断上下文，并按用户输入/实体检索相似 case，转换为 memory evidence。
4. `HistoricalCaseRetriever` 优先查询 `KnowledgeStore` 的 SQLite FTS5/BM25，失败时 fallback 到 `data/historical_cases` JSON 关键词打分。
5. `GraphRAGLocator` 调用 Graphify 内存索引定位候选代码，并返回一跳邻居、source files、matched keywords。
6. `LogSearchNode` 仅在 `allow_log_search=true` 时检索日志，结果进入 evidence 前会脱敏。
7. `HouyiSQLVerifier` 仅在 `allow_sql=true` 时执行受控 SQL 模板；`HouyiTool` 优先走 `MCPToolRegistry`，再 fallback 到环境变量 stdio adapter。
8. `DiagnosisSynthesizer` 聚合 evidence，输出摘要、置信度、缺失线索和下一步建议。
9. `DiagnosisStore` 持久化 case、evidence 和工具调用审计数据。

本地测试环境未安装 `langgraph` 时，`DiagnosisRuntimeGraph` 会使用同节点顺序 fallback；生产安装 `requirements.txt` 后使用 LangGraph `StateGraph`。

## 自动补线索是什么意思

自动补线索不是“凭空猜生产事实”。它的含义是：当用户输入里已经有一些锚点时，runtime 会用这些锚点去检索可验证来源，并把命中的内容作为 evidence。

示例：用户说“患者许欢提交重启订单报错，字段 clinical_situation 太长”。

Agent 会尝试补充：

- 从文本中抽取 `clinical_situation`、报错类型、可能的业务动作。
- 从历史 case 中查是否出现过相同字段或相同报错。
- 从 SQLite FTS 知识库中查相关排障文档。
- 从 Graphify 图谱中查字段名、类名、接口名或相邻代码节点。
- 如果 `allow_log_search=true`，再按时间、traceId、业务 ID 去日志平台查证。
- 如果 `allow_sql=true` 且命中白名单模板，再用 Houyi 做只读验证。

如果用户只说“线上有问题”，没有时间、业务 ID、接口、traceId、错误信息等锚点，Agent 会返回 `need_more_info` 和 `missing_slots`，不会强行给出虚假结论。

## SQLite 知识库与记忆

默认数据库：`data/diagnosis/diagnosis.db`。

配置项：

```text
DIAGNOSIS_DB_PATH=./data/diagnosis/diagnosis.db
KNOWLEDGE_DB_PATH=./data/diagnosis/diagnosis.db
```

### 知识库怎么补充

当前知识库可以用较收敛的方式继续补充，不需要先搭一个庞大的企业知识平台。

| 来源 | 做法 | 检索方式 |
|------|------|----------|
| 历史案例 JSON | 放入 `data/historical_cases/*.json`，启动 runtime 时 ingest | SQLite FTS5/BM25，失败时 fallback 关键词打分 |
| Markdown 排障文档 | 调用 `KnowledgeIngestor.ingest_markdown_docs()` 或 `KnowledgeIngestor.ingest_file()` | SQLite FTS5/BM25 |
| 单条知识 | 调用 `KnowledgeStore.upsert_document()` | SQLite FTS5/BM25 |
| 已诊断 case | runtime 结束时写入 `DiagnosisStore` | 相似 case 检索 |

SQLite FTS5/BM25 的作用接近轻量全文检索：它会根据关键词匹配、词频和文档相关性排序。它不是向量库，也不是简单 `if keyword in text` 的纯关键词判断。当前规模下它足够轻、可本地运行、便于测试。

### 记忆会保存什么

新版诊断记忆主要保存在 `DiagnosisStore`：

| 表/对象 | 保存内容 | 用途 |
|---------|----------|------|
| `diagnosis_cases` | case_id、用户输入、抽取实体、诊断阶段、摘要、时间 | 后续查最近 case 和相似 case |
| `diagnosis_evidence` | evidence 类型、来源、摘要、置信度、内容 preview | 后续作为历史 evidence 召回 |
| `diagnosis_tool_calls` | Graphify、日志、Houyi 等工具调用状态 | 审计和排查工具失败原因 |

这套诊断记忆与旧通用聊天记忆不同。`WorkingMemory`、`ShortTermMemory`、`LongTermMemory` 主要服务 `/api/chat`；新版 `/api/support/diagnose` 主要依赖 `DiagnosisStore`、`KnowledgeStore` 和 Graphify 图谱。

## 检索什么时候触发

| 节点 | 触发条件 | 作用 |
|------|----------|------|
| `_memory_load` | case 构建后 | 读取最近 case，检索相似 case |
| `_knowledge_retrieve` | 有用户消息或实体时 | 检索历史案例和 Markdown 文档 |
| `_graphify_locate` | 有字段、接口、类名、错误关键词时 | 定位代码候选节点和邻居关系 |
| `_log_search` | `allow_log_search=true` | 查询日志并脱敏 |
| `_houyi_verify` | `allow_sql=true` 且命中模板 | 执行受控只读 SQL 验证 |

## 上下文如何控制

诊断链路不会把所有历史内容都塞进一次响应，而是用以下方式控制上下文：

- 相似 case 使用 top_k 控制返回数量。
- SQLite FTS 查询使用 limit 控制文档数量。
- evidence 保存摘要和必要 preview，不默认展开完整长文本。
- Graphify 查询限制候选节点、一跳邻居和 source files 数量。
- 日志检索限制命中条数，并对 `message/raw` 做脱敏。
- 工具不可用时使用 gap evidence 表达缺口，不阻断主流程。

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

服务运行时不会自动继承 Codex 里的 MCP 配置。Agent 服务要用 Houyi，需要在部署环境里配置 `.mcp.json` 或相关环境变量。不要提交真实 cookie/token。Health 接口只展示配置状态，不展示密钥。

## Graphify 图谱

- 当前业务代码图谱位于 `C:/Users/admin/workspace/AI-mes/code/graphify-out/graph.json`。
- `GraphifyTool` 优先读取 `GRAPHIFY_GRAPH_PATH`；未配置时优先查找 `code/graphify-out/graph.json`，再回退到工作区根目录或仓库目录下的 `graphify-out/graph.json`。
- 当前实现使用本地 `graph.json` + 内存索引，不依赖 Neo4j/FalkorDB。
- Health 会检查关键节点：`DiagnosisRuntimeGraph`、`KnowledgeStore`、`MCPToolRegistry`、`GraphifyClient`、`SupportDiagnosisAgent`；缺失时返回 `stale`。

Graphify 用于代码定位，不用于查生产日志、数据库数据或用户会话。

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

## 前端/API 边界

当前后端已支持 `/api/support/diagnose`，但 `static/index.html` 仍是旧聊天测试页：

- 调用 `/api/chat`。
- 不调用 `/api/support/diagnose`。
- 不展示 `evidence`、`confidence`、`missing_slots`、`next_actions`。
- 不支持图片解析。

因此现在推荐通过 Swagger、curl 或其他 HTTP 客户端使用新版诊断接口。后续可以单独改造诊断工作台前端。

## 安全默认值

- 默认不执行 Houyi SQL。
- 默认不访问日志平台。
- 默认不触发深度排查 skill。
- Houyi 仅允许 SQL 模板和表/字段白名单。
- Houyi 不再只是“日志之后的验证器”：用户自然语言中的患者姓名、手机号尾号、门诊流水号、订单号等线索可先进入受控锚点解析。
- 锚点解析分为候选解析、业务数据观测和直接验证。候选解析、多候选、业务观测不会提升为已验证根因。
- SQL 结果可以反哺日志和代码图谱查询，但 evidence loop 受 `SUPPORT_DIAGNOSIS_MAX_INVESTIGATION_ROUNDS` 限制，默认最多 2 轮。
- 日志返回内容必须脱敏。
- Graphify / Houyi / 日志 / 持久化不可用时返回 evidence gap，不让主流程崩溃。

## 维护命令

```powershell
python -m unittest tests.test_support_diagnosis_mvp
python -m unittest discover tests
python scripts/support_diagnosis_readiness.py
python -c "from api.main import app; print(app.title)"
graphify update C:/Users/admin/workspace/AI-mes/code
```
