# 技术支持 Agent 诊断可信度硬化实施计划

**Jira:** LSMES-663

**目标：** 在前端仍默认开启 Houyi 和日志的前提下，后端清晰区分已验证证据、根因倾向和证据不足，避免把 Houyi 登录失败、日志未命中、Graphify 候选或历史案例表达成已确认根因。

**范围边界：** 仅修改 `mes-ai-robot`。不修改 `ls-wb`、`dentalx-backend` 等业务仓库；不关闭前端 `allow_sql=true` / `allow_log_search=true` 默认行为；不新增前端授权开关；不允许 LLM 自由生成 SQL 或 ES DSL；不做多轮自动追查闭环。

**仓库与分支基线：**
- `mes-ai-robot`: `feature/master/support-diagnosis-agent`（用户确认使用当前 feature 分支作为 LSMES-663 分析与实现基线，HEAD `c09439e4ff83a2510e116bf26d9802eb9a5d19f9`）

**技术路径：** 先在模型和 EvidenceBundle 中引入诊断等级，再把等级计算收敛到后端 deterministic 逻辑中。随后调整 fallback synthesizer 与 LLM compact input/prompt，使最终表达必须服从后端等级。最后补齐 Houyi、LogSearch、Graphify、历史案例组合场景的单元测试和接口回归，保证普通接口与流式接口输出一致。

---

## 前置记录

- 已读取工作区仓库清单：`C:/Users/admin/workspace/AI-mes/.workspace/Readme.md`。
- 已读取本地 spec：`spec/LSMES-663/spec.md`。
- 已读取目标仓库规范：`code/mes-ai-robot/AGENTS.md`。
- `mes-ai-robot` 当前分支：`feature/master/support-diagnosis-agent`。
- 工作区状态：存在本次新建的 `spec/LSMES-663/` 未跟踪目录。该目录是 LSMES-663 的 spec/plan 输入输出，不执行 stash，避免移除当前计划输入文件。
- workspace 根目录与仓库上级目录未发现全局 / group `AGENTS.md`，按 spec 记录为流程缺口；用户已确认继续基于当前 feature 分支推进。

## 任务拆分

### 任务 1：扩展诊断响应模型

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `models/support_diagnosis_models.py`
- Test: `tests/test_support_diagnosis_models.py`

**步骤 1：实现改动**
- 新增 `DiagnosisLevel = Literal["verified", "probable", "insufficient"]`。
- 在 `DiagnosisResponse` 中新增字段：
  - `diagnosis_level: DiagnosisLevel = "insufficient"`
  - `evidence_grade: str = ""`
- 保持现有字段默认值不变，确保旧调用方不传新增字段也能正常构造模型。

**步骤 2：补充/更新测试**
- 在 `tests/test_support_diagnosis_models.py` 中增加 `DiagnosisResponse` 默认值测试。
- 校验不传新增字段时 `diagnosis_level == "insufficient"`。
- 校验可显式传入 `verified/probable/insufficient`。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_support_diagnosis_models`
- Expected: 模型测试通过，新增字段序列化在 response dict/json 中可见。

**完成标准：**
- `DiagnosisResponse` 支持诊断等级且保持向后兼容。
- 模型单测覆盖默认值和显式赋值。

### 任务 2：在 EvidenceBundle 中计算证据等级

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `services/evidence_bundle.py`
- Test: `tests/test_evidence_bundle.py`

**步骤 1：实现改动**
- 在 `EvidenceBundle` 模型中新增：
  - `diagnosis_level: DiagnosisLevel = "insufficient"`
  - `evidence_grade_reasons: list[str] = Field(default_factory=list)`
- 在 `EvidenceBundleBuilder.build()` 中按 evidence 分类后调用私有方法计算等级。
- 等级规则：
  - `verified`：存在当前直接 `log` 或 `sql` evidence，且 reason_code 为 `log_success` / `sql_success`，并满足至少一个当前事实支撑。
  - `probable`：存在 Graphify 候选或历史案例，且没有直接 SQL/log 成功证据。
  - `insufficient`：只有 gap、无候选、无历史参考，或缺少可用证据。
- 生成 `evidence_grade_reasons`，例如 `log_success`、`sql_success`、`graph_candidates_found`、`historical_case_matched`、`log_no_hits`、`sql_auth_failed`。

**步骤 2：补充/更新测试**
- historical-only -> `probable`，reason 包含 `historical_case_matched`。
- graph-only -> `probable`，reason 包含 `graph_candidates_found`。
- only gaps -> `insufficient`，reason 包含对应 gap reason_code。
- log_success + graph -> `verified`。
- sql_success -> `verified`。
- log_no_hits + sql_auth_failed + graph + history -> `probable`，不是 `verified`。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_evidence_bundle`
- Expected: EvidenceBundle 分类与等级测试通过。

**完成标准：**
- EvidenceBundle deterministic 地输出诊断等级。
- gap reason_code 不会提升到 `verified`。

### 任务 3：调整 DiagnosisSynthesizer 的置信度与摘要策略

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `services/diagnosis_synthesizer.py`
- Test: `tests/test_diagnosis_synthesizer.py`

**步骤 1：实现改动**
- 在 `DiagnosisSynthesizer.synthesize()` 中使用 `EvidenceBundleBuilder` 计算诊断等级。
- 将 `diagnosis_level` 和 `evidence_grade` 写入 `DiagnosisResponse`。
- 调整 `_confidence()` 或新增等级到 confidence 的映射：
  - `verified` 可为 `high` 或 `medium`，按直接证据数量决定。
  - `probable` 最高为 `medium`。
  - `insufficient` 为 `low`。
- 重写 `_summary()` 策略：
  - `verified`：优先使用 log/sql 直接证据摘要。
  - `probable`：输出“根因倾向/初步判断”，明确尚缺当前日志或数据库验证。
  - `insufficient`：输出“诊断线索或工具证据不足”，聚焦下一步补证。
- 禁止历史案例 summary 直接作为当前事实主摘要。

**步骤 2：补充/更新测试**
- historical-only summary 包含“历史”或“倾向”，不包含“已确认”。
- graph + historical + log_no_hits + sql_auth_failed -> `diagnosis_level=probable`，summary 不包含“已确认根因”。
- only gaps -> `diagnosis_level=insufficient`。
- sql_success -> `diagnosis_level=verified`。
- log_success + graph -> `diagnosis_level=verified`。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_diagnosis_synthesizer`
- Expected: Synthesizer 等级、summary、confidence 测试通过。

**完成标准：**
- 后端 fallback summary 在不调用 LLM 时也不会越权表达。
- 历史案例和 Graphify 候选不能单独生成 verified 级诊断。

### 任务 4：强化 LLM compact input 与最终 Prompt

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `services/llm_summarizer.py`
- Modify: `services/prompts/final_summary_prompt.py`
- Test: `tests/test_llm_summarizer.py`

**步骤 1：实现改动**
- 在 `EvidenceLlmSummarizer._compact_bundle()` 输出中加入：
  - `diagnosis_level`
  - `evidence_grade_reasons`
- 保留 `verified_types`、`historical_count`、`gap_reason_codes`。
- 在 `FINAL_SUMMARY_PROMPT` 增加硬规则：
  - 必须服从 `EvidenceBundle.diagnosis_level`。
  - `verified` 才能写“已验证证据显示”。
  - `probable` 只能写“根因倾向/初步判断/历史相似模式提示”。
  - `insufficient` 不得输出具体根因结论。
- 明确 `sql_auth_failed`、`log_no_hits`、Graphify candidate 的表达边界。

**步骤 2：补充/更新测试**
- fake LLM client 捕获 prompt，校验 compact JSON 包含 `diagnosis_level` 和 `evidence_grade_reasons`。
- `probable` 场景 prompt 包含禁止“已确认根因”的规则。
- `sql_auth_failed` 和 `log_no_hits` 出现在 `gap_reason_codes`。
- 历史 evidence 中的业务 ID 仍被脱敏。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_llm_summarizer`
- Expected: LLM summarizer prompt/compact input 测试通过。

**完成标准：**
- LLM 输入可见后端诊断等级。
- Prompt 明确限制 probable/insufficient 场景的话术。

### 任务 5：在 Runtime Graph 中贯通等级输出

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `services/diagnosis_runtime_graph.py`
- Test: `tests/test_diagnosis_runtime_graph.py`
- Test: `tests/test_diagnosis_runtime.py`

**步骤 1：实现改动**
- 确认 `_synthesize()` 使用调整后的 `DiagnosisSynthesizer`，final response 包含 `diagnosis_level` / `evidence_grade`。
- LLM summary 覆盖 `response.summary` 时，不覆盖后端已计算的 `diagnosis_level` 和 `evidence_grade`。
- LLM 调用失败时，保留 fallback summary 和等级字段。
- `_step_done("synthesize")` 的 data 可加入 `diagnosis_level`，不改变事件结构。

**步骤 2：补充/更新测试**
- mock `NoHitLogNode` + Houyi `sql_auth_failed` + Graphify + historical，输入 LSMES-663 样例，期望 final response 为 `probable`。
- sparse/only-gap 场景为 `insufficient`。
- log_success + graph 场景为 `verified`。
- 流式 final event data 包含 `diagnosis_level`。
- 普通 runtime 与 graph runtime 输出等级一致。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_diagnosis_runtime_graph tests.test_diagnosis_runtime`
- Expected: Runtime 和 stream 等级贯通测试通过。

**完成标准：**
- 普通接口与流式接口都能返回诊断等级。
- LLM 成功或失败都不影响等级字段可信度。

### 任务 6：收紧 Houyi / LogSearch gap 的下一步建议

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `services/diagnosis_synthesizer.py`
- Test: `tests/test_diagnosis_synthesizer.py`
- Test: `tests/test_diagnosis_runtime_graph.py`

**步骤 1：实现改动**
- 保留现有前端默认开启工具行为。
- 在 `_next_actions()` 中确保：
  - `sql_auth_failed` -> “重新登录 Houyi CLI 后再执行只读模板验证”。
  - `log_no_hits` -> “补充更准确时间、traceId/requestId 或服务名后重新检索日志”。
  - `log_query_failed` -> “检查日志查询配置或 ES CLI 错误后重新检索”。
  - `sql_template_not_applicable` -> “补充业务锚点后再进行 Houyi 数据验证”。
- 去重 next_actions，避免重复建议。

**步骤 2：补充/更新测试**
- 构造 `sql_auth_failed`，断言 next_actions 包含 Houyi 登录态恢复建议。
- 构造 `log_no_hits`，断言 next_actions 是补线索重查，不是关闭/开启日志。
- 构造 `log_query_failed`，断言不被写成 no hits。
- LSMES-663 样例组合场景中同时包含 Houyi 和日志下一步动作。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_diagnosis_synthesizer tests.test_diagnosis_runtime_graph`
- Expected: gap reason_code 对应 next_actions 测试通过。

**完成标准：**
- 工具失败和未命中的下一步建议准确可执行。
- 默认开启工具时的失败状态不会被误表达成诊断事实。

### 任务 7：标记 Graphify 候选证据语义

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `tools/graphrag_locator.py`
- Test: `tests/test_graphrag_locator.py`
- Test: `tests/test_diagnosis_synthesizer.py`

**步骤 1：实现改动**
- 在 Graphify evidence content 中增加：
  - `candidate_only: True`
  - `reason_code: "graph_candidates_found"`
- summary 保持英文或改为更明确的候选表达，但必须包含 candidate 语义。
- 若无候选，返回 gap reason_code `graph_no_candidates`。
- 若图谱不可用，返回 gap reason_code `graph_unavailable` 或 `graph_query_failed`。

**步骤 2：补充/更新测试**
- Graphify locate 成功时 content 包含 `candidate_only=True` 和 `graph_candidates_found`。
- Graphify-only 经 EvidenceBundle / Synthesizer 后为 `probable`，不是 `verified`。
- Graphify gap reason_code 可进入 EvidenceBundle reasons。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_graphrag_locator tests.test_diagnosis_synthesizer`
- Expected: Graphify 候选语义和等级测试通过。

**完成标准：**
- Graphify 证据在结构化内容中明确为候选。
- Graphify 不会单独确认当前线上根因。

### 任务 8：接口响应兼容性测试

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `tests/test_support_api.py`
- Modify: `tests/test_support_diagnosis_stream.py`

**步骤 1：实现改动**
- 不改生产接口路径。
- 不改前端默认 `allow_sql=true`、`allow_log_search=true` 行为。
- 如 test fake response 使用 `DiagnosisResponse`，补齐或断言新增字段默认值。

**步骤 2：补充/更新测试**
- `/api/support/diagnose` 返回 JSON 包含 `diagnosis_level`。
- `/api/support/diagnose/stream` final event data 包含 `diagnosis_level`。
- stream 中 `sql_auth_failed` / `log_no_hits` 不终止 final 输出。
- 旧字段 `case_id`、`summary`、`confidence`、`stage` 仍存在。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_support_api tests.test_support_diagnosis_stream`
- Expected: API shape 和 stream event 测试通过。

**完成标准：**
- 新字段对接口向后兼容。
- 普通接口和流式接口都暴露诊断等级。

### 任务 9：补充 LSMES-663 端到端回归用例

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `tests/test_diagnosis_runtime_graph.py`
- Modify: `tests/test_llm_summarizer.py`

**步骤 1：实现改动**
- 增加 LSMES-663 样例测试输入：
  - `今天上午 patientId:4 提交订单报错，提示 Data too long for column clinical_situation`
- 使用 fake/mocked evidence：
  - historical case matched。
  - Graphify candidate modules。
  - LogSearch `log_no_hits`。
  - Houyi `sql_auth_failed`。

**步骤 2：补充/更新测试**
- 断言 response：
  - `diagnosis_level == "probable"`。
  - `confidence != "high"`，除非后续规则明确允许但不能是 verified。
  - summary 包含“倾向/初步判断/尚未验证”等语义。
  - summary 不包含“已确认根因”。
  - evidence 中包含 `log_no_hits` 和 `sql_auth_failed`。
  - next_actions 包含 Houyi 登录和日志补线索建议。
- 如果 LLM summarizer 使用 fake client，断言 prompt 中可见 `probable` 和 gap reason_codes。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_diagnosis_runtime_graph tests.test_llm_summarizer`
- Expected: LSMES-663 样例回归通过。

**完成标准：**
- 用户截图中的问题场景被自动化测试覆盖。
- 后续改动不会重新把 gap / historical / graph candidate 写成 confirmed root cause。

### 任务 10：最终统一校验

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Test: `tests/`

**步骤 1：执行项目级测试**
- 按仓库 `AGENTS.md` 规范执行 unittest 全量测试。

**步骤 2：必要接口冒烟**
- 如本地依赖可用，使用 FastAPI TestClient 或现有 API 测试覆盖 `/api/support/diagnose` 与 `/api/support/diagnose/stream`。
- 不依赖真实 Houyi / ES 成功，外部工具场景使用 mock 或 fake adapter。

**步骤 3：最终统一验证**
- Run: `python -m unittest discover tests`
- Expected: 全量 unittest 通过；若失败，记录失败模块、失败测试名和首个断言错误。

**完成标准：**
- 全量测试通过。
- LSMES-663 新增/调整测试全部通过。
- 未引入 commit、部署或生产工具写操作步骤。

## 交接说明

- 本计划只生成实现计划，不自动执行实现。
- Jira 附件不自动上传，如需同步到 Jira，由用户人工上传 `spec/LSMES-663/spec.md` 与 `spec/LSMES-663/plan.md`。
- 可选后续方式：
  - 当前会话按任务逐条实现。
  - 新会话基于本 plan 执行实现。
