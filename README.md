# MES 技术支持诊断 Agent

本项目是面向 MES 生产问题排查的技术支持诊断 Agent。当前主链路由 `SupportDiagnosisAgent + DiagnosisRuntimeGraph` 承载，支持从自然语言问题中抽取线索，结合历史案例、SQLite FTS 知识库、Graphify 代码图谱、可选日志检索和受控 Houyi SQL 模板，输出可追溯的诊断结论、证据、缺失线索和下一步建议。

旧的 `/api/chat`、Supervisor、多 Agent 客服能力仍保留为兼容入口；新版技术支持诊断请优先使用 `/api/support/diagnose`。

## 核心能力

| 能力 | 当前实现 |
|------|----------|
| 自然语言诊断 | 从用户描述中抽取时间、traceId、业务 ID、接口、错误类型、字段名等线索 |
| 诊断运行时 | `DiagnosisRuntimeGraph`，生产环境优先使用 LangGraph StateGraph，本地缺依赖时顺序 fallback |
| 诊断记忆 | `DiagnosisStore` 持久化 case、evidence、tool_call，支持最近 case 和相似 case 召回 |
| 知识库 | `KnowledgeStore` 使用 SQLite FTS5/BM25 检索历史案例和 Markdown 文档 |
| 代码定位 | `GraphifyTool/GraphifyClient` 读取 `graphify-out/graph.json`，返回代码候选节点和邻居关系 |
| 日志检索 | `LogSearchTool` 只读 adapter，默认关闭，开启后对日志内容脱敏 |
| Houyi 验证 | `HouyiSQLVerifier` + SQL 模板白名单，默认关闭，可通过 MCP Registry 或 stdio adapter 接入 |
| 健康检查 | `/api/support/diagnose/health` 与 `scripts/support_diagnosis_readiness.py` |
| 兼容入口 | `OnlineIssueTroubleshootingAgent` 优先调用新版诊断链路，失败时回退旧逻辑 |

## 快速开始

```powershell
pip install -r requirements.txt
Copy-Item .env.example .env
python -m api.main
```

服务启动后访问：

- Swagger UI：`http://localhost:8000/docs`
- 服务健康检查：`http://localhost:8000/health`
- 诊断健康检查：`http://localhost:8000/api/support/diagnose/health`

执行本地 readiness 检查：

```powershell
python scripts/support_diagnosis_readiness.py
```

## 主要接口

| 端点 | 方法 | 说明 |
|------|------|------|
| `/api/support/diagnose` | POST | 新版技术支持诊断入口 |
| `/api/support/diagnose/health` | GET | 诊断链路健康检查 |
| `/api/chat` | POST | 旧通用聊天/兼容入口 |
| `/api/history/{session_id}` | GET | 旧聊天会话历史 |
| `/api/tools` | GET | MCP 工具列表 |
| `/api/tools/call` | POST | MCP 工具调用 |
| `/api/metrics` | GET | 系统指标 |
| `/health` | GET | 服务健康检查 |

## 诊断请求示例

```powershell
curl -X POST http://localhost:8000/api/support/diagnose `
  -H "Content-Type: application/json" `
  -d '{"message":"患者许欢提交重启订单报错，提示 Data too long for column clinical_situation","source":"chat","attachments":[],"options":{"allow_sql":false,"allow_log_search":false,"allow_deep_investigation":false}}'
```

请求体核心字段：

| 字段 | 说明 |
|------|------|
| `message` | 用户自然语言问题，建议包含时间、业务 ID、traceId、接口、错误信息 |
| `source` | 来源，例如 `chat`、`wechat`、`api` |
| `attachments` | 预留字段，当前不做图片/OCR 解析 |
| `options.allow_sql` | 是否允许执行受控 Houyi SQL 模板，默认 `false` |
| `options.allow_log_search` | 是否允许访问日志检索 adapter，默认 `false` |
| `options.allow_deep_investigation` | 深度排查预留开关，默认 `false` |

响应重点字段：

| 字段 | 说明 |
|------|------|
| `summary` | 诊断摘要 |
| `confidence` | 置信度，取决于 evidence 完整度 |
| `stage` | 当前诊断阶段，例如 `diagnosed`、`need_more_info` |
| `evidence` | 历史 case、知识库、Graphify、日志、Houyi 或 gap 证据 |
| `missing_slots` | 仍缺少的关键信息 |
| `next_actions` | 建议技术支持继续补充或验证的动作 |

## 运行流转

```mermaid
flowchart TD
    U["用户自然语言问题"] --> API["POST /api/support/diagnose"]
    API --> Agent["SupportDiagnosisAgent"]
    Agent --> Runtime["DiagnosisRuntimeGraph"]
    Runtime --> Case["CaseBuilder 抽取线索"]
    Case --> Memory["DiagnosisStore 相似 case"]
    Memory --> Knowledge["KnowledgeStore SQLite FTS"]
    Knowledge --> Graph["GraphRAGLocator"]
    Graph --> Graphify["Graphify 代码图谱"]
    Graphify --> Log["LogSearchNode 可选日志"]
    Log --> Houyi["HouyiSQLVerifier 可选 SQL"]
    Houyi --> Synth["DiagnosisSynthesizer"]
    Synth --> Persist["DiagnosisStore 持久化"]
    Persist --> Resp["DiagnosisResponse"]
```

如果线索严重不足，Agent 会返回 `need_more_info`，提示用户补充时间、traceId、业务 ID、接口或完整错误信息。

## 记忆与知识库

新版诊断链路主要使用诊断专用记忆，不深度依赖旧聊天记忆。

| 类型 | 实现 | 用途 |
|------|------|------|
| 请求内状态 | `DiagnosisState` | 保存单次诊断流转中的 case 和 evidence |
| 诊断长期记忆 | `DiagnosisStore` | 保存 `diagnosis_cases`、`diagnosis_evidence`、`diagnosis_tool_calls` |
| 文档知识库 | `KnowledgeStore` | SQLite FTS5/BM25 检索历史案例和 Markdown 排障文档 |
| 代码知识图谱 | Graphify `graph.json` | 定位代码节点、文件、邻居关系和候选排查路径 |
| 旧聊天记忆 | `WorkingMemory`、`ShortTermMemory`、`LongTermMemory` | 服务 `/api/chat` 的通用聊天上下文 |

## Graphify

Graphify 图谱默认查找顺序：

1. `GRAPHIFY_GRAPH_PATH`
2. 工作区 `code/graphify-out/graph.json`
3. 仓库根目录或工作区根目录下的 `graphify-out/graph.json`

readiness 会检查关键节点是否存在，例如 `DiagnosisRuntimeGraph`、`KnowledgeStore`、`MCPToolRegistry`、`GraphifyClient`、`SupportDiagnosisAgent`。如果图谱存在但缺少新版关键节点，会标记为 `stale`，提示重新生成图谱。

## 日志与 Houyi 安全边界

- 默认 `allow_log_search=false`，不会访问日志平台。
- 默认 `allow_sql=false`，不会执行 Houyi SQL。
- 日志返回内容会进行手机号、身份证、token、cookie、长密钥脱敏。
- Houyi SQL 必须命中白名单模板和表字段白名单。
- Houyi 可用于两类动作：先根据患者姓名、门诊流水号等自然语言线索解析候选业务锚点，再在确认唯一业务 ID 后做业务数据观测。
- 患者姓名、手机号尾号、机构、医生等弱锚点只会产生候选证据；多候选时必须让用户确认，不能直接写成已验证根因。
- `SUPPORT_DIAGNOSIS_EVIDENCE_LOOP_ENABLED=true` 时，诊断链路最多按 `SUPPORT_DIAGNOSIS_MAX_INVESTIGATION_ROUNDS` 执行有限多轮，让 SQL 查出的业务 ID 反哺日志/代码查询，或让日志命中的业务 ID 接力 Houyi。
- Graphify、日志、Houyi、持久化不可用时会返回 gap evidence，不让主流程崩溃。

## 前端现状

`static/index.html` 当前是旧通用聊天测试页，调用 `/api/chat`，只支持文本输入和通用聊天响应展示。它不是新版诊断专用前端，也不会展示 `DiagnosisResponse.evidence`、`confidence`、`missing_slots`、`next_actions`。

当前后端 `/api/support/diagnose` 已可通过 Swagger、curl 或其他 HTTP 客户端调用。图片输入和 OCR 解析尚未实现。

## 目录结构

```text
api/                         # FastAPI 入口与路由
agents/                      # Agent 入口、Supervisor、兼容 Agent
models/                      # Pydantic / dataclass 数据模型
services/                    # Runtime、诊断记忆、知识库、业务服务
tools/                       # Graphify、日志、Houyi、MCP 等工具封装
memory/                      # 旧通用聊天记忆组件
data/                        # 本地诊断数据库与历史案例
docs/                        # 诊断 Agent 文档
static/                      # 旧聊天测试页面
tests/                       # unittest 测试
scripts/                     # readiness 和维护脚本
```

## 常用验证命令

```powershell
python -m unittest discover tests
python scripts/support_diagnosis_readiness.py
python -c "from api.main import app; print(app.title)"
```

专项测试：

```powershell
python -m unittest tests.test_support_diagnosis_mvp
python -m unittest tests.test_support_diagnosis_hardening
python -m unittest tests.test_support_diagnosis_production_hardening
```

## 后续进化演进

- 将 `static/index.html` 改造为诊断专用工作台，直接调用 `/api/support/diagnose`。
- 增加 `case_id/session_id`，支持多轮补充线索后合并到同一个诊断 case。
- 接入真实日志平台 adapter 或日志 MCP adapter。
- 增加 Markdown、Jira、triage 报告批量 ingest 流程。


