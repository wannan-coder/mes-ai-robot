# 技术支持 Agent 证据链增强设计

## 用户确认内容

- 当前分析与后续实现基线使用 `feature/master/support-diagnosis-agent` 分支。
- 本次不使用 Jira 号，设计目录使用 `spec/support-diagnosis-agent-hardening/`。
- P0 范围冻结为：ES 真实命中能力、Houyi 字段长度模板、服务名/API 抽取、历史案例降噪。
- LLM 只允许辅助补充结构化线索和最终表达，不允许自由生成 SQL 或 ES DSL。
- 设计不能只覆盖 `clinical_situation` 和 `timeout` 两个样例，必须覆盖同类问题族，包括嵌套字段、path 字段、多 index、多服务、复杂日志正文等场景。

## 流程与仓库约束

- 工作区清单来自 `C:/Users/admin/workspace/AI-mes/.workspace/Readme.md`，目标仓库为 `code/mes-ai-robot`。
- 目标仓库当前分支为 `feature/master/support-diagnosis-agent`，工作区干净。
- 已读取目标仓库 `AGENTS.md`。
- workspace 根目录未发现全局 `AGENTS.md`，按 `ls-brainstorming` 规范记录为流程缺口；由于用户明确要求在当前 feature 分支继续，本设计继续推进。
- 本仓库约束要求 Houyi 查询必须走受控模板，日志检索必须显式允许或环境默认开启；外部工具不可用时返回 evidence gap，不应导致主流程崩溃。

## 背景与现状

当前技术支持 Agent 已经具备基础闭环：

- 前端可以发起对话。
- FastAPI 后端可以接收诊断请求。
- LLM 可通过 OpenAI-compatible API 生成最终回复。
- Graphify、LogSearch、Houyi 都已接入诊断链路。
- EvidenceBundle 已经区分当前事实、历史参考、证据缺口和 guardrails。

但当前仍未达到可靠线上排障状态，主要问题不是最终 LLM 表达，而是上游 evidence 质量不稳定：

- ES 查询错误、profile 失效、字段不匹配可能被误报为 `log_no_hits`。
- Houyi 已能查询，但模板粒度不足，`patientId + field` 不能直接验证字段长度。
- timeout 类问题缺少业务锚点时，Houyi 模板不适用容易被表达成数据库失败。
- Graphify 能返回候选模块，但没有日志/SQL 支撑时不能当作已验证根因。
- 历史案例召回仍可能跨问题类型污染，例如 timeout 问题召回 Data too long 历史案例。

## 目标

P0 目标是让 Agent 在“能用”的基础上变成“证据可信、缺口可解释”：

1. 日志查询能区分查询失败、profile 失效、确实无命中、部分命中。
2. Houyi 能对常见业务锚点执行更精确的只读模板验证。
3. CaseBuilder 能抽取服务名、API 名、字段名和错误关键词。
4. 历史案例召回按问题类型和关键实体降噪。
5. 最终 LLM 只基于 EvidenceBundle 表达，不能把历史案例或 gap 写成当前已验证事实。

## 非目标

- 不允许 LLM 自由拼 SQL。
- 不允许 LLM 自由生成 ES DSL。
- 不在本任务中修改 `dentalx-backend`、`ls-wb` 等业务仓库。
- 不把 Graphify 候选模块直接当作根因确认。
- 不在 P0 做复杂多轮自动调查闭环；P0 只做单轮证据链增强和清晰缺口表达。

## 问题族覆盖范围

设计按证据需求分组，而不是按两个样例硬编码。

### 数据库字段与数据异常类

典型输入：

- `Data too long for column clinical_situation`
- `帮我核对 patientId:73657 最近就诊记录的 clinical_situation 字段长度`
- `baseInfo.clinicalSituation 保存失败`
- 状态不一致、枚举非法、字段为空、金额/数量异常等。

证据需求：

- Houyi 字段或状态只读模板。
- 可选日志查询确认错误栈。
- Graphify 定位字段写入路径。

### 接口超时与调用失败类

典型输入：

- `ares-api generateRegisterNo 超时`
- 第三方 API timeout。
- 网关 502、RPC 调用失败。

证据需求：

- 日志优先。
- Graphify 定位服务和方法。
- 只有日志或用户输入提供业务 ID 后，才进一步查 Houyi。

### 链路追踪与请求定位类

典型输入：

- `traceId=xxx 今天上午接口报错`
- `requestId=xxx timeout`

证据需求：

- 日志精确查询。
- 从日志中提取 service、api、patientId、orderId、visitId 等二阶段线索。

### 嵌套字段与复杂日志结构类

典型输入或数据形态：

- ES 字段为 `fields.app`、`kubernetes.labels.app`、`json.request.patientId`。
- 日志正文在 `rest_message`，业务参数在 JSON 字符串里。
- mapping 中存在 nested 类型字段。

证据需求：

- profile 探测多字段候选。
- 支持 path 字段读取。
- 对 mapping 明确为 nested 的字段使用模板化 nested query。
- 对 JSON 正文字段先命中日志，再后处理解析。

## 推荐方案

采用“证据链优先增强”方案：

- CaseBuilder 负责抽取结构化线索。
- Planner 负责决定应查什么。
- Adapter 负责安全执行模板。
- EvidenceBundle 负责证据分类。
- LLM 只负责最终表达。

不采用“只调 prompt”的方案，因为它无法修复 ES 查询体错误、profile 错误、Houyi 模板不足等上游问题。

不在 P0 采用“LLM 直接规划查询”的方案。LLM 可作为 clue normalizer 辅助，但执行层仍必须使用白名单模板。

## 架构边界

```mermaid
flowchart LR
  A["用户输入"] --> B["CaseBuilder: 规则抽取 + 可选 LLM clue 补全"]
  B --> C["EvidencePlanner"]
  C --> D["Graphify: 代码候选"]
  C --> E["LogSearch: ES CLI 模板查询"]
  C --> F["Houyi: 只读 SQL 模板"]
  D --> G["EvidenceBundle"]
  E --> G
  F --> G
  H["历史案例/知识库"] --> G
  G --> I["LLM 最终总结"]
```

### CaseBuilder

职责：

- 抽取时间窗口。
- 抽取业务锚点：`patient_id`、`order_id`、`visit_id`、`trace_id`、`request_id`。
- 抽取服务候选：如 `ares-api`、`ares-openapi`。
- 抽取 API 名和 API path：如 `generateRegisterNo`、`/api/register`。
- 抽取字段名：如 `clinical_situation`、`baseInfo.clinicalSituation`。
- 抽取错误关键词：如 `timeout`、`Data too long`。
- 产出 warnings，例如低置信、字段映射失败、trace 与业务 ID 疑似混淆。

### EvidencePlanner

职责：

- 基于 clues 决定日志查询计划。
- 基于业务锚点和字段决定 Houyi 模板计划。
- 基于 service/api/field/error_type 决定 Graphify 查询关键词。
- 基于问题类型决定是否召回历史案例。

P0 可先不新增完整 Planner 类，但实现必须按这个边界组织，避免继续把模板选择散落在 runtime 中。

### Tool Adapters

职责：

- ES CLI adapter 只根据 `LogSearchPlan` 生成模板查询。
- Houyi adapter 只执行白名单 SQL 模板。
- Graphify adapter 只返回候选代码模块。

### EvidenceBundleBuilder

职责：

- `verified_evidence`：真实 log/sql/graph 命中。
- `historical_evidence`：历史案例，仅参考。
- `gaps`：工具失败、无命中、缺参数、模板不适用。
- `guardrails`：给最终 LLM 的硬规则。

### EvidenceLlmSummarizer

职责：

- 基于 EvidenceBundle 组织最终回复。
- 不做新证据推理。
- 不把历史案例写成当前事实。
- 不把 gap 写成已验证。

## 核心数据结构

### ExtractedClues

```python
class ExtractedClues(BaseModel):
    time_window: TimeWindow
    trace_id: ClueValue | None
    request_id: ClueValue | None
    patient_id: ClueValue | None
    order_id: ClueValue | None
    visit_id: ClueValue | None
    service_candidates: list[ClueValue]
    api_names: list[ClueValue]
    api_paths: list[ClueValue]
    fields: list[ClueValue]
    error_keywords: list[ClueValue]
    raw_terms: list[ClueValue]
    warnings: list[str]
```

### LogIndexProfile

当前单 index、单字段 profile 不足，建议升级为多候选字段：

```python
class LogIndexProfile(BaseModel):
    instance: str
    index_patterns: list[str]
    time_fields: list[str]
    trace_fields: list[str]
    request_fields: list[str]
    service_fields: list[str]
    message_fields: list[str]
    nested_paths: list[str]
    verified_at: str
```

设计要求：

- index 支持 `applog_ares-api_YYYY-MM-DD`、`applog_ares-openapi_YYYY-MM-DD`、`applog_*_YYYY-MM-DD` 等模式。
- service 字段支持 `serviceName`、`service`、`appName`、`app`、`app_name`、`fields.app`。
- message 字段支持 `message`、`msg`、`rest_message`、`content`、`stacktrace`、`log`。
- trace/request 字段支持顶层字段、path 字段和正文后处理。

### LogSearchPlan

```python
class LogSearchPlan(BaseModel):
    mode: Literal[
        "trace_exact",
        "request_exact",
        "service_api_keyword",
        "business_keyword",
        "keyword_time",
        "profile_probe",
    ]
    index_patterns: list[str]
    time_window: TimeWindow
    service: str | None
    api_names: list[str]
    trace_id: str | None
    request_id: str | None
    business_terms: list[str]
    error_keywords: list[str]
    search_fields: list[str]
    nested_paths: list[str]
    limit: int
    reason: str
```

执行优先级：

1. 有高置信 traceId：`trace_exact`。
2. 有 requestId：`request_exact`。
3. 有 service + API/error keyword：`service_api_keyword`。
4. 有业务锚点 + keyword：`business_keyword`。
5. 只有时间 + keyword：`keyword_time`。
6. profile 不可信或缺失：`profile_probe`。

### HouyiTemplatePlan

```python
class HouyiTemplatePlan(BaseModel):
    template: str
    params: dict
    reason: str
    applicability: Literal["applicable", "not_applicable", "missing_params"]
```

P0 模板族：

- `visit_field_length_by_patient_id`
- `visit_field_length_by_visit_id`
- `recent_visits_by_patient_id`
- `orders_by_patient_id_recent`
- `order_status_by_order_id`

外部字段到 DB 字段必须通过白名单映射：

```text
baseInfo.clinicalSituation -> ace_patients_visit.clinical_situation
clinicalSituation -> ace_patients_visit.clinical_situation
clinical_situation -> ace_patients_visit.clinical_situation
```

映射不到时返回 `sql_template_missing`，禁止 LLM 猜表名或字段名。

## ES 查询生成策略

Adapter 根据 `LogSearchPlan` 生成模板化 query：

- 普通字段：`term`、`range`、`multi_match`。
- `.keyword` 字段：优先 exact term，失败再 text match。
- path 字段：使用 dot path 普通查询。
- nested 字段：仅当 mapping 明确字段类型为 nested 时，才生成 nested query。
- JSON 正文：先搜 `rest_message/message`，命中后后处理解析。

ES CLI `search query --query` 传入内部 query，不再额外包一层顶层 `query`。

CLI exit code 为 0 但 JSON 中 `success:false` 时，必须作为 `log_query_failed`。

## 异常处理与 reason_code

### 日志侧

```text
log_disabled
log_profile_missing
log_profile_stale
log_query_failed
log_query_too_broad
log_no_hits
log_success
log_partial_success
```

要求：

- 缓存 profile 必须校验 index 和关键字段是否仍可用。
- stale profile 不允许被表达成 no hits。
- 多 index 或多字段部分失败时返回 partial success。
- `log_no_hits` 只表示查询成功但无命中。

时间窗口策略：

- 用户给了明确时间，按用户时间归一。
- `今天上午` 归一为当天上午窗口。
- 有 traceId/requestId 但无时间，默认最近 24 小时。
- 无时间且无 trace，默认最近 2 小时，并标记低置信。
- `最近` 默认最近 24 小时，并建议补更准确时间。

无命中降级：

1. `service_api_keyword` 无命中，降级为同服务宽关键词。
2. 同服务宽关键词无命中，降级为跨服务关键词。
3. 降级必须限制 index 和时间窗口，并记录每一步 plan。

### Houyi 侧

```text
sql_disabled
sql_auth_failed
sql_template_missing
sql_template_not_applicable
sql_missing_params
sql_query_failed
sql_no_rows
sql_success
sql_partial_success
```

要求：

- 模板不适用不是失败，例如 timeout 问题缺少业务锚点时返回 `sql_template_not_applicable`。
- `patient_id + field` 优先字段长度模板。
- `visit_id + field` 优先字段长度模板。
- row_count > 0 但没有目标字段或字段长度时，不能算字段验证完成。

### Graphify 侧

```text
graph_unavailable
graph_no_candidates
graph_candidates_found
graph_low_confidence
```

要求：

- Graphify 只作为代码路径候选。
- 没有 SQL/log 直接证据时，Graphify 不应单独把置信度推到 high。
- 如果 service/api/field 都未命中，应返回 gap 或低置信候选。

### 历史案例侧

```text
memory_skipped_low_signal
memory_matched_pattern
memory_filtered_type_mismatch
```

要求：

- Data too long 只召回字段/数据库容量类案例。
- timeout 只召回超时/调用链类案例。
- 只有泛词命中时不进入 historical_evidence。
- 历史案例不单独把最终置信度推到 high。

## LLM 输入与模板约束

最终给 LLM 的输入仍使用 EvidenceBundle：

```yaml
current_case:
  authoritative_entities: {}
  normalized_clues: {}
verified_evidence:
  - type: log/sql/graph
    reason_code: log_success/sql_success/graph_candidates_found
historical_evidence:
  - historical_only: true
gaps:
  - reason_code: log_query_failed/sql_template_not_applicable
guardrails:
  - 历史案例不能替代当前证据
  - 未命中和查询失败必须区分
  - Graphify 候选不是根因确认
```

LLM 输出约束：

- 只有历史案例时，只能说“倾向”或“参考历史模式”。
- 有 SQL/log 直接证据时，才能说“已验证证据显示”。
- `log_query_failed` 表达为日志查询失败，不得表达为日志未命中。
- `log_no_hits` 表达为当前查询条件未命中，不得表达为线上无该问题。
- `sql_template_not_applicable` 表达为缺少业务锚点暂不适用数据库验证，不得表达为数据库读取失败。

## 前端表达要求

P0 前端仍保持简单对话，但回复中应能看出证据状态：

- 已验证证据。
- 历史参考。
- 当前证据缺口。
- 下一步需要补什么。

如后续扩展 UI，可在消息底部展示轻量状态：

```text
证据状态：
- 日志：查询成功 / 未命中 / 查询失败 / profile 失效
- Houyi：模板执行成功 / 模板不适用 / 未授权 / 查询失败
- Graphify：候选代码已定位 / 无候选 / 不可用
```

## 测试策略

### 单元测试

CaseBuilder：

- `patientId:73657 clinical_situation` 抽出 `patient_id=73657`、`field=clinical_situation`。
- `baseInfo.clinicalSituation` 通过白名单映射为 `clinical_situation`。
- `ares-api generateRegisterNo timeout threshold 10 sec` 抽出 `service=ares-api`、`api_names=["generateRegisterNo"]`、`error_keywords=["timeout"]`。
- `patientId:4` 不能误抽成 `trace_id=4`。
- 嵌套日志字段如 `fields.app`、`kubernetes.labels.app` 不被当作 SQL 字段。

LogSearchPlanner：

- 有 traceId 时走 `trace_exact`。
- 有 service + api + timeout 时走 `service_api_keyword`。
- 只有 keyword + time 时走 `keyword_time`。
- 没时间没 trace 时默认最近 2 小时并标低置信。
- `今天上午` 归一为当天上午窗口。

ElasticsearchCliLogSearchAdapter：

- cached profile 指向不存在 index 时触发 stale/rediscover。
- CLI exit code 0 但 `success:false` 时返回 `log_query_failed`。
- query body 不再错误包顶层 `query`。
- `rest_message/app/app_name/fields.app` 被识别为候选字段。
- mapping 含 nested path 时生成 nested 模板查询。
- 多 index 查询部分失败时返回 `log_partial_success`。

HouyiSQLVerifier：

- `patient_id + clinical_situation` 选择字段长度模板。
- `visit_id + field` 选择字段长度模板。
- timeout 无业务锚点返回 `sql_template_not_applicable`。
- 外部字段映射不到时返回 `sql_template_missing`。
- SQL 仍只走白名单模板。

DiagnosisStore：

- timeout 不召回 Data too long 历史案例。
- 只有泛词不召回。
- 历史案例不进入 verified evidence。
- 历史案例不单独把置信度推到 high。

EvidenceBundle / LLM compact input：

- `log_query_failed` 与 `log_no_hits` 可区分。
- `sql_template_not_applicable` 不被表达成数据库失败。
- Graphify 候选无 SQL/log 支撑时不被标成已验证根因。

### 集成测试

字段长度类：

- 输入：`帮我核对 patientId:73657 最近就诊记录的 clinical_situation 字段长度`
- 期望：Houyi 选择字段长度模板；summary 给出字段长度 evidence，或明确 no rows。

timeout 日志类：

- 输入：`今天上午 ares-api 请求门诊流水号接口 generateRegisterNo 超时，提示 timeout threshold 10 sec`
- 期望：LogSearch 走 `service_api_keyword`；Houyi 返回 not applicable；历史 Data too long 不进入参考。

trace 精确定位类：

- 输入：`traceId=xxx 今天上午接口报错 timeout`
- 期望：LogSearch 走 `trace_exact`；日志命中后可提取二阶段线索。

nested/path 字段类：

- 输入：`查 ares-api fields.app=ares-api 的 timeout 日志`
- 期望：adapter 识别 path 字段，不错误生成 SQL。

profile stale 类：

- 缓存不存在 index。
- 期望：不返回 `log_no_hits`，而是 rediscover 或 `log_profile_stale`。

## 验收标准

- 不再把 ES 查询错误表达成日志未命中。
- 不再把 Houyi 模板不适用表达成数据库读取失败。
- `patientId + field` 能直接走字段长度模板。
- `ares-api + generateRegisterNo + timeout` 能按服务/API 查日志。
- 支持 mapping 探测后的 path/nested 字段模板查询。
- 历史案例只能辅助，不污染当前 ID，不跨问题类型乱召回。
- 最终回复能清楚区分已验证证据、历史参考、当前缺口和下一步动作。

## 后续执行建议

建议后续实现按以下顺序拆分：

1. 修 ES CLI adapter 的 query shape、success:false 识别、profile stale 校验。
2. 增强 CaseBuilder 的 service/api/field/path 抽取。
3. 增强 LogSearchPlanner 和 LogIndexProfile。
4. 增加 Houyi 字段长度模板和外部字段白名单映射。
5. 增强历史案例召回 gating。
6. 调整 EvidenceBundle compact input 和最终 prompt reason_code 表达。
7. 补齐单元测试与 mock 集成测试。
