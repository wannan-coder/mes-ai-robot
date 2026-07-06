# Support Diagnosis Evidence Guardrails 实施计划

**Jira:** N/A，本次按本地 feature 目录执行

**目标：** 修复技术支持诊断链路中的实体误抽、历史 case 污染、日志检索兜底语义和最终 LLM 汇总约束，让当前问题、历史参考、工具证据和 gap 缺口明确分层。

**范围边界：** 只修改 `mes-ai-robot`。不修改 `dentalx-backend`、`ls-wb` 等业务仓库；不允许 LLM 自由拼 SQL / ES DSL；不改变 `/api/support/diagnose` 的主要响应结构；不在计划中包含 commit 或部署动作。

**仓库与分支基线：**
- `mes-ai-robot`: 当前分支 `feature/master/support-diagnosis-agent`
- 说明：用户确认本任务暂不使用 Jira key / fixVersions，计划基于当前 feature 分支继续。当前工作区已有本 feature 相关未提交改动，计划阶段不执行 stash。

**技术路径：** 先修规则抽取和回归测试，阻断 `patientId` 误入 `trace_id`。再降噪诊断记忆，避免旧 LLM summary 污染当前结论。随后引入 `EvidenceBundle` 和最终总结 prompt，把当前事实、已验证证据、历史参考和 gap 明确分层。最后把日志检索改成 `LogSearchPlan` 驱动，补齐默认时间范围和 reason_code，统一执行局部测试与最终回归。

---

### 任务 1：修复 CaseBuilder 实体与时间抽取

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `services/case_builder.py`
- Test: `tests/test_case_builder.py`

**步骤 1：实现改动**
- 调整 `NAMED_KEYS` 和 `_extract_named_value()`，要求 `tid` / `TID` / `traceId` / `requestId` 等 key 使用完整边界匹配，不能匹配 `patientId` 中的 `tId`。
- 增加 `patientId444`、`patientId:444`、`patient_id=444` 等 patient id 写法的兼容抽取。
- 缩窄 `TIME_PATTERNS` 中中文相对时间的匹配范围，让 `今天上午 patientId:4 提交订单报错` 只抽出 `今天上午`。
- 对提取值做尾部标点清理，避免 `444:`、`4，` 等异常值进入 entities。

**步骤 2：补充/更新测试**
- 增加 `patientId:4` 只生成 `patient_id=4`，不生成 `trace_id` 的测试。
- 增加 `patientId444` 生成 `patient_id=444` 的测试。
- 增加 `traceId:abc123` 仍能生成 `trace_id=abc123` 的测试。
- 增加 `今天上午 patientId:4...` 的 `time_window == "今天上午"` 测试。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_case_builder`
- Expected: CaseBuilder 相关测试全部通过。

**完成标准：**
- `patientId` 不再被误抽成 `trace_id`。
- 非标准 patient id 写法可被稳定归一。
- 时间窗口不会吞掉后续业务信息。

---

### 任务 2：定义结构化线索模型并保持 API 兼容

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `models/support_diagnosis_models.py`
- Modify: `services/case_builder.py`
- Test: `tests/test_support_diagnosis_models.py`
- Test: `tests/test_case_builder.py`

**步骤 1：实现改动**
- 在 `models/support_diagnosis_models.py` 中新增 `ClueValue`、`TimeWindow`、`ExtractedClues`。
- 在 `InvestigationCase` 上新增可选字段 `clues: ExtractedClues | None = None`。
- 在 `CaseBuilder.build()` 中继续填充原 `entities`，同时构造 `case.clues`。
- 高置信规则字段标记为 `source="rule"`、`confidence="high"`。

**步骤 2：补充/更新测试**
- 验证 `InvestigationCase` 序列化兼容，不影响既有 `DiagnosisResponse`。
- 验证 `CaseBuilder` 同时输出 `entities["patient_id"]` 和 `clues.patient_id.value`。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_support_diagnosis_models tests.test_case_builder`
- Expected: 模型序列化与 CaseBuilder 测试全部通过。

**完成标准：**
- 新结构化 clues 可用。
- 旧 API response 和旧 entities 读取方式仍可继续工作。

---

### 任务 3：降噪 DiagnosisMemory 召回

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `services/diagnosis_store.py`
- Modify: `services/diagnosis_runtime_graph.py`
- Test: `tests/test_diagnosis_store.py`
- Test: `tests/test_diagnosis_runtime_graph.py`

**步骤 1：实现改动**
- 修改 `DiagnosisStore.search_similar_cases()`，匹配字段移除 `response_json`，只基于 `user_input`、`symptom`、`entities_json` 等输入侧字段。
- 调整 `_response_summary()` 的使用路径，不再把旧 LLM summary 直接作为当前 `DiagnosisMemory` evidence summary。
- 修改 `DiagnosisRuntimeGraph._similar_case_evidence()`，summary 使用中性描述，例如 `Similar diagnosis case found` 或提炼后的 `root_cause_pattern`。
- 在 historical memory evidence 的 `content` 中增加 `historical_only=true`、`matched_reason`、`case_id`、`score`。

**步骤 2：补充/更新测试**
- 构造历史 case response 中含 `patientId:1`、当前 query 为 `patientId:4` 的场景，验证返回 evidence 不暴露旧 summary 里的 `patientId:1`。
- 验证 `matched_fields` 不包含 `response`。
- 验证 memory evidence content 中有 `historical_only=true`。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_diagnosis_store tests.test_diagnosis_runtime_graph`
- Expected: 诊断存储与 runtime graph 测试全部通过。

**完成标准：**
- 历史 LLM response 不再参与相似匹配。
- 旧 patientId/orderId/traceId 不会作为当前事实暴露给最终 LLM。

---

### 任务 4：引入 EvidenceBundle 分类层

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Create: `services/evidence_bundle.py`
- Modify: `models/support_diagnosis_models.py`
- Modify: `services/diagnosis_runtime_graph.py`
- Test: `tests/test_evidence_bundle.py`
- Test: `tests/test_diagnosis_runtime_graph.py`

**步骤 1：实现改动**
- 新增 `EvidenceBundle` 模型或 dataclass，包含 `current_case`、`verified_evidence`、`historical_evidence`、`gaps`、`guardrails`。
- 新增 `EvidenceBundleBuilder`，把 `graph/log/sql` 中有效 evidence 归入 `verified_evidence`，把 `historical_case` 归入 `historical_evidence`，把 `gap` 归入 `gaps`。
- 构造 `current_case.authoritative_entities`，优先从 `case.clues` 读取，兜底使用 `case.entities`。
- 在 `DiagnosisRuntimeGraph._synthesize()` 中构造 bundle，传给最终 LLM 汇总器。

**步骤 2：补充/更新测试**
- 验证 `sql/log/graph` 分类进入 `verified_evidence`。
- 验证 `historical_case` 分类进入 `historical_evidence`。
- 验证 `gap` 分类进入 `gaps`。
- 验证 `current_case.authoritative_entities.patient_id == "4"`。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_evidence_bundle tests.test_diagnosis_runtime_graph`
- Expected: bundle 分类和 runtime 汇总链路测试通过。

**完成标准：**
- 最终 LLM 不再直接接收散乱 evidence list。
- 当前事实、历史参考、gap 缺口在结构上可区分。

---

### 任务 5：抽出最终总结 Prompt 并约束 LLM 输入

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Create: `services/prompts/final_summary_prompt.py`
- Modify: `services/llm_summarizer.py`
- Test: `tests/test_llm_summarizer.py`

**步骤 1：实现改动**
- 新增 `FINAL_SUMMARY_PROMPT` 常量，包含 current case authoritative、historical only、gap not evidence、无 log/sql 不得声称已验证等硬规则。
- 修改 `EvidenceLlmSummarizer`，新增或改造方法接收 `EvidenceBundle`，user message 只传 bundle JSON。
- 保留 sanitization，避免 secrets 或长原文透传。
- 当 LLM 不可用时，保留现有 `DiagnosisSynthesizer` 的规则兜底 summary。

**步骤 2：补充/更新测试**
- 使用 fake LLM client 捕获 messages，验证 system prompt 包含关键 guardrails。
- 验证 user message 是 bundle JSON，而不是平铺 evidence 文本。
- 构造当前 `patient_id=4`、历史 summary 含 `patientId:1` 的 bundle，验证 prompt 输入中历史 evidence 有 `historical_only=true`。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_llm_summarizer`
- Expected: LLM summarizer prompt 与输入格式测试通过。

**完成标准：**
- LLM 最终总结只基于 EvidenceBundle。
- Prompt 明确禁止历史 ID 覆盖当前 ID。

---

### 任务 6：实现 LogSearchPlan 和日志默认时间策略

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `models/support_diagnosis_models.py`
- Create: `services/log_search_plan.py`
- Modify: `tools/log_search.py`
- Modify: `tools/elasticsearch_cli_adapter.py`
- Test: `tests/test_log_search.py`
- Test: `tests/test_elasticsearch_cli_adapter.py`

**步骤 1：实现改动**
- 新增 `LogSearchPlan` 模型，包含 `mode`、`time_window`、`trace_id`、`request_id`、`service`、`keywords`、`fields`、`limit`、`reason`。
- 新增规则型 `LogSearchPlanner`：
  - 有高置信 `trace_id` -> `trace_exact`，无用户时间时默认最近 24 小时。
  - 有 `request_id` -> `request_exact`，无用户时间时默认最近 24 小时。
  - 有服务候选 + 错误关键词 -> `service_keyword`。
  - 有时间 + 错误关键词 -> `keyword_time`。
  - profile 不明确时 -> `profile_probe`。
- 修改 `LogSearchNode.collect()`，先生成 plan，再执行 adapter 查询，并把 plan 写入 evidence content。
- 修改日志 no hits / disabled / failed 返回，增加 `reason_code`。
- 确保 `profile_probe` 只用于字段识别，不进入当前诊断 verified evidence。

**步骤 2：补充/更新测试**
- 有 traceId 且无时间，plan 为 `trace_exact`，时间范围为最近 24 小时。
- 无 traceId，有 `今天上午` + 错误关键词，plan 为 `keyword_time`。
- 无时间无 trace，有错误关键词，默认最近 2 小时，并提示补充时间或 traceId。
- `profile_probe` evidence 标记 `not_diagnostic_evidence=true` 或归入 gap。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_log_search tests.test_elasticsearch_cli_adapter`
- Expected: 日志计划、默认时间和 ES adapter 测试通过。

**完成标准：**
- 日志查询不再依赖误抽 traceId。
- 无命中和工具失败有明确 reason_code。
- 最新日志不会被当作当前诊断证据。

---

### 任务 7：细分 Houyi evidence reason_code

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `tools/houyi_query_templates.py`
- Modify: `tools/houyi_tool.py`
- Modify: `tools/houyi_cli_adapter.py`
- Test: `tests/test_houyi_query_templates.py`
- Test: `tests/test_houyi_cli_adapter.py`

**步骤 1：实现改动**
- 统一 Houyi gap content 中的 `reason_code`：
  - `sql_disabled`
  - `sql_template_missing`
  - `sql_auth_failed`
  - `sql_no_rows`
  - `sql_success`
- 当 CLI 返回认证失败文案时映射为 `sql_auth_failed`。
- 模板执行成功但 `row_count == 0` 时映射为 `sql_no_rows`，summary 明确为模板查无记录。
- 模板执行成功且有结果时保持 `type="sql"`，content 标记 `reason_code="sql_success"`。

**步骤 2：补充/更新测试**
- 认证失败错误映射到 `sql_auth_failed`。
- 空结果映射到 `sql_no_rows`。
- 成功结果映射到 `sql_success`。
- 未授权执行时仍为 `sql_disabled`。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_houyi_query_templates tests.test_houyi_cli_adapter`
- Expected: Houyi 模板与 CLI adapter 测试通过。

**完成标准：**
- Houyi 失败类型可被最终 LLM 和前端明确区分。
- `sql_no_rows` 不会被误总结成数据库已验证无问题。

---

### 任务 8：更新 runtime 汇总与前端最小展示语义

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `services/diagnosis_runtime_graph.py`
- Modify: `services/diagnosis_synthesizer.py`
- Modify: `static/index.html`
- Test: `tests/test_diagnosis_runtime_graph.py`
- Test: `tests/test_support_api.py`

**步骤 1：实现改动**
- 在 runtime 中把 `EvidenceBundle` 保存到 case 或 response 的内部 content，不破坏外部响应字段。
- 调整 `DiagnosisSynthesizer` 的缺口表达：
  - `log_no_hits` 输出“当前日志查询未命中/证据不足”。
  - `log_disabled` 才提示开启日志检索。
  - `sql_auth_failed` 提示重新登录 Houyi CLI。
- 前端保持简单对话，但可在回复下方显示最小 evidence 状态，例如 `日志未命中`、`Houyi 已验证`、`Graphify 已定位`，避免用户误以为所有工具都成功。

**步骤 2：补充/更新测试**
- 构造 `log_no_hits`，验证 next_actions 不再写“允许日志检索”，而是提示补 traceId/时间/服务名。
- 构造 `sql_auth_failed`，验证 next_actions 提示 Houyi 登录态。
- API response 仍包含 `case_id`、`summary`、`confidence`、`stage`、`evidence`。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_diagnosis_runtime_graph tests.test_support_api`
- Expected: runtime 和 API 测试通过。

**完成标准：**
- 用户看到的下一步建议与真实工具状态一致。
- 前端不再把 no hits 误表达成未开启。

---

### 任务 9：端到端问题用例验证

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Test: `tests/test_support_diagnosis_mvp.py`
- Test: `tests/test_support_api.py`

**步骤 1：补充/更新测试**
- 增加端到端测试用例：
  - 输入：`今天上午 patientId:4 提交订单报错，提示 Data too long for column clinical_situation`
  - 期望：`case.entities.patient_id == "4"`。
  - 期望：`case.entities` 不包含误抽的 `trace_id=4`。
  - 期望：最终 summary 不出现“当前 patientId:1”。
  - 期望：无日志命中时 summary/next_actions 使用“日志证据不足/未命中”。
- 使用 fake LLM 或 deterministic fake client 避免测试依赖真实 ModelScope。

**步骤 2：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_support_diagnosis_mvp tests.test_support_api`
- Expected: MVP 和 API 端到端测试通过。

**完成标准：**
- 截图中出现的 `patientId:4 -> patientId:1` 污染场景被测试覆盖。
- 无真实日志命中时，表达保持谨慎且准确。

---

### 任务 10：最终统一校验

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Test: `tests/`
- Verify: `api/support.py`
- Verify: `static/index.html`

**步骤 1：全量单测**
- Run: `python -m unittest discover tests`
- Expected: 全量 unittest 通过。

**步骤 2：健康检查**
- Run: `python -c "from dotenv import load_dotenv; load_dotenv(); from fastapi.testclient import TestClient; from api.main import app; print(TestClient(app).get('/api/support/diagnose/health').json())"`
- Expected: health 返回 `status=ok`，并能看到 LLM / Houyi CLI / ES CLI / Graphify 配置状态，不泄露密钥。

**步骤 3：本地接口冒烟**
- Run: 使用 TestClient 调用 `/api/support/diagnose`，message 为 `今天上午 patientId:4 提交订单报错，提示 Data too long for column clinical_situation`，options 打开 `allow_sql` 和 `allow_log_search`。
- Expected:
  - HTTP 200。
  - 返回 `case_id`。
  - evidence 至少包含 historical / graph / sql 或明确 reason_code gap。
  - summary 不把当前对象写成 `patientId:1`。
  - 日志无命中时使用“证据不足/未命中”，不声称日志已验证。

**完成标准：**
- 全量测试通过。
- 健康检查不泄露敏感信息。
- 关键问题用例冒烟通过。
- 若失败，记录失败命令、失败摘要和优先定位文件。

