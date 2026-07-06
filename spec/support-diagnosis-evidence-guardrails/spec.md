# Support Diagnosis Evidence Guardrails Spec

## 1. 背景与问题

当前 `SupportDiagnosisAgent + DiagnosisRuntimeGraph` 已经能接入 LLM、Houyi CLI、ES CLI、Graphify 和前端聊天入口，但在真实诊断链路中暴露出一组证据污染与兜底语义问题：

- `CaseBuilder` 会把 `patientId:4` 中的 `tId` 误抽成 `trace_id=4`，导致日志检索按错误 trace 查询。
- `patientId444` 等非标准写法不能稳定归一为 `patient_id=444`。
- `time_window` 抽取过宽，例如 `今天上午 patientId:4 提交订单报错` 会整体进入时间字段。
- `DiagnosisStore.search_similar_cases()` 会匹配并暴露旧 `response_json`，最终 LLM 可能把历史 case 里的 `patientId:1` 当作当前问题对象。
- `EvidenceLlmSummarizer` 直接拼接散乱 evidence，缺少 “当前实体优先、历史案例仅供参考、gap 不是事实” 的硬约束。
- 日志检索缺少明确的 `LogSearchPlan` 和默认时间策略，`no hits`、`profile missing`、`query failed` 等语义没有区分。

本 spec 目标是定义后端诊断链路中不同模块的接口、字段、LLM 输入、Prompt 模板边界与兜底措施，避免当前实体被历史案例污染，并让日志/Houyi/Graphify 等工具结果以可靠 evidence 进入最终诊断。

## 2. 用户确认内容

已确认的关键设计决策：

- LLM 只做线索归一化、查询计划建议和最终总结。
- ES / Houyi 执行仍全部走受控模板。
- 不允许 LLM 自由拼 ES DSL / SQL。
- 不允许 LLM 覆盖高置信当前实体。
- 模块边界采用 `CaseBuilder -> LlmClueNormalizer -> Memory/Knowledge/Graphify/Log/Houyi -> EvidenceBundleBuilder -> LlmFinalSummarizer -> Persist`。
- 新增结构化 `ExtractedClues`、`LogSearchPlan`、`EvidenceBundle` 思路，短期保留现有 API response 兼容。
- 日志检索必须有默认时间边界；最新日志只能用于 profile probe，不能直接作为当前问题诊断证据。
- 最终 LLM 输入必须是结构化 `EvidenceBundle`，需要明确 prompt 模板。

流程备注：

- 工作区根目录 `C:\Users\admin\workspace\AI-mes\AGENTS.md` 未发现。
- 已读取目标仓库 `C:\Users\admin\workspace\AI-mes\code\mes-ai-robot\AGENTS.md`。
- 当前分析基于 `feature/master/support-diagnosis-agent` 分支和现有代码。

## 3. 当前链路分析

现有主链路位于：

- `services/diagnosis_runtime_graph.py`
- `services/case_builder.py`
- `services/diagnosis_store.py`
- `services/llm_summarizer.py`
- `tools/log_search.py`
- `tools/elasticsearch_cli_adapter.py`

当前流程：

```text
case_build
  -> memory_load
  -> knowledge_retrieve
  -> graphify_locate
  -> log_search
  -> houyi_verify
  -> synthesize
  -> evidence_persist
```

主要问题是：实体抽取、历史记忆、日志计划、最终 LLM 汇总之间缺少清晰边界。所有 evidence 被近似平铺给 LLM，导致历史 case、gap、真实工具结果混杂。

## 4. 目标与非目标

目标：

- 修正 `CaseBuilder` 对 `patientId`、`traceId`、时间窗口等关键字段的抽取。
- 将当前实体、历史案例、真实工具证据、gap 缺口明确分层。
- 定义最终给 LLM 的 `EvidenceBundle` 输入结构和 prompt 模板。
- 定义日志检索的 `LogSearchPlan`、默认时间范围和失败语义。
- 降低历史 case 对当前诊断结论的污染。
- 保持现有 `/api/support/diagnose` response 结构基本兼容。

非目标：

- 不允许 LLM 自由拼 SQL。
- 不允许 LLM 自由拼 ES DSL 或 CLI 命令。
- 初版不强制实现完整 `LlmClueNormalizer` 和 `LOG_PLAN_PROMPT`，可作为 P1/P2。
- 不在本任务修改 `dentalx-backend`、`ls-wb` 等业务仓库。

## 5. 模块边界

推荐目标链路：

```text
SupportDiagnosisAgent
  -> DiagnosisRuntimeGraph
    -> CaseBuilder
    -> LlmClueNormalizer
    -> DiagnosisMemoryRetriever
    -> KnowledgeRetriever
    -> GraphRAGLocator
    -> LogSearchPlanner
    -> LogSearchExecutor
    -> HouyiVerifier
    -> EvidenceBundleBuilder
    -> LlmFinalSummarizer
    -> DiagnosisStore
```

模块职责：

- `CaseBuilder`：规则抽取强标识，包括 `patientId`、`orderId`、`traceId`、`requestId`、`time_window`、错误字段。
- `LlmClueNormalizer`：LLM 辅助补充弱线索，如服务候选、错误关键词、日志查询意图；不得覆盖高置信规则字段。
- `DiagnosisMemoryRetriever`：召回相似模式，不直接把旧 LLM summary 原文给最终 LLM。
- `KnowledgeRetriever`：召回静态历史案例或知识库，并标记为 historical only。
- `GraphRAGLocator`：基于字段、接口、错误关键词定位代码候选 evidence。
- `LogSearchPlanner`：根据线索生成受控日志查询计划。
- `LogSearchExecutor`：只执行模板化 ES CLI 查询。
- `HouyiVerifier`：只执行受控 SQL 模板。
- `EvidenceBundleBuilder`：将 evidence 分类为 verified、historical、gaps。
- `LlmFinalSummarizer`：只基于 `EvidenceBundle` 生成最终中文回复。

## 6. 数据结构

### 6.1 ClueValue

```python
class ClueValue(BaseModel):
    value: str
    source: Literal["rule", "llm", "user", "log", "sql", "knowledge"]
    confidence: Literal["high", "medium", "low"]
    reason: str = ""
```

### 6.2 TimeWindow

```python
class TimeWindow(BaseModel):
    raw: str = ""
    normalized_start: str | None = None
    normalized_end: str | None = None
    confidence: Literal["high", "medium", "low"] = "low"
```

### 6.3 ExtractedClues

```python
class ExtractedClues(BaseModel):
    time_window: TimeWindow
    trace_id: ClueValue | None = None
    request_id: ClueValue | None = None
    patient_id: ClueValue | None = None
    order_id: ClueValue | None = None
    visit_id: ClueValue | None = None
    work_order_id: ClueValue | None = None
    service_candidates: list[ClueValue] = []
    error_keywords: list[ClueValue] = []
    fields: list[ClueValue] = []
    api_paths: list[ClueValue] = []
    warnings: list[str] = []
```

兼容策略：

- `InvestigationCase.entities` 短期保留。
- 内部新增 `case.clues: ExtractedClues | None` 后，后续节点优先读 `case.clues`。
- 对外 `DiagnosisResponse` 暂不破坏。

### 6.4 LogSearchPlan

```python
class LogSearchPlan(BaseModel):
    mode: Literal[
        "trace_exact",
        "request_exact",
        "keyword_time",
        "service_keyword",
        "profile_probe",
    ]
    time_window: TimeWindow
    trace_id: str | None = None
    request_id: str | None = None
    service: str | None = None
    keywords: list[str] = []
    fields: list[str] = []
    limit: int = 50
    reason: str = ""
```

执行顺序：

```text
1. trace_exact: 有高置信 trace_id
2. request_exact: 有 request_id
3. service_keyword: 有服务候选 + 错误关键词
4. keyword_time: 有时间 + 错误关键词
5. profile_probe: profile 不明确或需要字段抽样
```

### 6.5 EvidenceBundle

```python
class EvidenceBundle(BaseModel):
    current_case: dict
    verified_evidence: list[Evidence]
    historical_evidence: list[Evidence]
    gaps: list[Evidence]
    guardrails: list[str]
```

分类规则：

- `log`、`sql_success`、有效 `graph` 进入 `verified_evidence`。
- `historical_case`、`DiagnosisMemory`、静态知识案例进入 `historical_evidence`。
- 工具失败、未配置、无命中、模板缺失、profile 不明确进入 `gaps`。

## 7. LLM Prompt 与输入格式

### 7.1 必需模板：FINAL_SUMMARY_PROMPT

建议新增：

```text
services/prompts/final_summary_prompt.py
```

核心 system prompt：

```text
你是 MES 技术支持诊断助手。
你只能根据 EvidenceBundle 输出诊断结论。

硬性规则：
1. current_case.authoritative_entities 中的 ID 是当前问题唯一可信 ID。
2. historical_evidence 只表示历史相似模式，不代表当前对象。
3. gaps 是证据缺口，不能作为已验证事实。
4. 没有 log evidence 时，不得声称日志已验证。
5. 没有 sql evidence 时，不得声称数据库已验证。
6. 如果只有 historical_evidence，应使用“根因倾向/历史相似提示”，不能使用“已确认根因”。

输出结构：
- 根因倾向 / 初步判断
- 已验证证据
- 历史参考
- 证据缺口
- 下一步建议
```

User message 只传结构化 JSON：

```python
messages = [
    {"role": "system", "content": FINAL_SUMMARY_PROMPT},
    {"role": "user", "content": json.dumps(evidence_bundle, ensure_ascii=False)},
]
```

### 7.2 可后置模板：CLUE_NORMALIZER_PROMPT

用途：

- 输入用户原文 + 规则抽取结果。
- 输出 `ExtractedClues` JSON。
- 只能补充低置信线索，不能覆盖高置信规则字段。

### 7.3 可选模板：LOG_PLAN_PROMPT

用途：

- 当规则无法生成足够好的 `LogSearchPlan` 时，由 LLM 输出计划 JSON。
- 不允许输出 ES DSL。
- 不允许输出 CLI 命令。

初版建议 `LogSearchPlan` 先由规则生成，`LOG_PLAN_PROMPT` 后置。

## 8. 日志默认策略

日志检索必须有时间边界：

```text
用户给明确时间:
  使用用户时间

用户说“刚才 / 最近 / 现在”:
  默认最近 2 小时

用户没给时间，但有 traceId/requestId:
  默认最近 24 小时

用户没给时间，也没有 traceId/requestId:
  默认最近 2 小时 + 错误关键词
  同时返回 gap/next_action 提示补充时间或 traceId

profile_probe:
  可以读取最新 3-5 条日志
  仅用于识别字段，不进入诊断证据
```

重要约束：

- 不能默认取“最新日志”作为当前问题证据。
- 最新日志只能用于 profile 探测。
- `profile_probe` evidence 必须标记 `not_diagnostic_evidence=true` 或等价语义。

## 9. 异常与兜底语义

### 9.1 LogSearch gap reason_code

```text
log_disabled:
  日志检索未开启

log_no_hits:
  已检索，但当前查询无命中

log_profile_missing:
  ES profile 未发现或字段不明确

log_query_failed:
  ES CLI 调用失败

log_query_too_broad:
  缺少时间/trace/关键词，查询风险太高，主动不查
```

最终 LLM 可表达：

```text
当前日志证据不足
本次查询未命中
需要补充 traceId / 更准确时间 / 服务名
```

最终 LLM 禁止表达：

```text
日志验证没有异常
生产日志没有问题
```

### 9.2 Houyi reason_code

```text
sql_disabled:
  SQL 查询未开启

sql_template_missing:
  当前线索没有匹配到受控模板

sql_auth_failed:
  Houyi CLI 登录态失效

sql_no_rows:
  模板执行成功，但没有数据

sql_success:
  模板执行成功，有结果
```

只有 `sql_success` 可作为强 verified evidence。`sql_no_rows` 应清晰表达为模板查无记录，不得被总结成数据库已验证没有问题。

### 9.3 历史案例降噪

历史 memory evidence 结构应避免直接暴露旧 LLM summary：

```json
{
  "type": "historical_case",
  "source": "DiagnosisMemory",
  "historical_only": true,
  "case_id": "...",
  "matched_reason": ["error_keyword", "field"],
  "root_cause_pattern": "clinical_situation field too long"
}
```

如果只有历史案例，没有当前日志/SQL/Graphify 证据，最终回复应使用：

```text
根因倾向
历史相似案例提示
尚缺当前请求日志/数据验证
```

不能使用：

```text
已确认根因
```

## 10. 落地步骤

### Step 1: 修 CaseBuilder

- 修 `tid` / `patientId` 边界。
- 支持 `patientId444 -> patient_id=444`。
- 修复时间窗口贪婪抽取。
- 补 CaseBuilder 单测。

### Step 2: 降噪 DiagnosisMemory

- `search_similar_cases()` 不再匹配 `response_json`。
- `_similar_case_evidence()` 不直接使用旧 response summary。
- 历史 evidence 增加 `historical_only` / `matched_reason` / `root_cause_pattern`。

### Step 3: 引入 EvidenceBundle

- 新增 bundle builder。
- 分类 `verified_evidence`、`historical_evidence`、`gaps`。
- `EvidenceLlmSummarizer` 改为只接收 bundle。
- 暂不改 API response。

### Step 4: 引入 FINAL_SUMMARY_PROMPT

- 从 `llm_summarizer.py` 抽出模板。
- 明确 current_case authoritative。
- 明确 historical/gap 不能当事实。

### Step 5: 改 LogSearchPlan

- 规则生成日志查询计划。
- 实现默认时间范围。
- 细分 gap reason_code。
- `profile_probe` 仅用于 profile，不进诊断证据。

### Step 6: 端到端验证

- `patientId:4` 不再输出 `patientId:1`。
- Houyi / Graphify / ES CLI 配置可用。
- 无日志命中时表达为“当前日志证据不足”。

## 11. 测试策略

### CaseBuilder 测试

- `patientId:4` 只抽 `patient_id=4`，不抽 `trace_id=4`。
- `patientId444` 支持抽 `patient_id=444`。
- `traceId:abc123` 正确抽 `trace_id=abc123`。
- `今天上午 patientId:4...` 只抽 `time_window=今天上午`。
- 没有时间时 `missing_slots` 包含 `time_window`。

### Memory 污染测试

- 相似 case 检索不能因为旧 `response_json` 里的 `patientId:1` 污染当前 `patientId:4`。
- `DiagnosisMemory` evidence 不应直接暴露旧 LLM summary 里的具体业务 ID。
- `historical_evidence` 必须带 `historical_only=true` 或等价标记。

### EvidenceBundle 测试

- `sql/log/graph` 进入 `verified_evidence`。
- `historical_case` 进入 `historical_evidence`。
- `gap` 进入 `gaps`。
- `current_case.authoritative_entities` 保留当前 `patient_id=4`。

### FinalSummary Prompt 测试

- 当前 `patient_id=4`，历史案例 `patient_id=1`，最终 summary 不得出现“当前 patientId:1”。
- 没有 log evidence 时，不得出现“日志已验证”。
- 只有 `historical_evidence` 时，使用“根因倾向/历史相似”，不用“已确认”。

### LogSearchPlan 测试

- 有 `trace_id` -> `trace_exact`，默认最近 24 小时。
- 无 `trace_id` + 有时间 + 错误关键词 -> `keyword_time`。
- 无时间无 trace -> 最近 2 小时 + gap/next_action 提醒补充。
- `profile_probe` 最新日志不进入诊断 evidence。

## 12. 验收标准

- AC1: `patientId:4` / `patientId444` 不会被抽成 `trace_id`。
- AC2: 历史 case 中的 `patientId` 不会覆盖当前 `patientId`。
- AC3: 最终 LLM 只基于 `EvidenceBundle` 汇总。
- AC4: 无日志命中时输出“日志证据不足/未命中”，不输出“日志已验证”。
- AC5: `profile_probe` 最新日志不进入当前诊断证据。
- AC6: Houyi / Graphify / ES CLI 任一失败时返回明确 `reason_code` gap，不阻断主流程。
- AC7: 全量 `python -m unittest discover tests` 通过。

