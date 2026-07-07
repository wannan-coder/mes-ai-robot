# LSMES-663 执行结果

## Jira 信息与执行时间

- Jira: `LSMES-663`
- 执行时间: 2026-07-07
- 执行 skill: `ls-executing-plans`

## 输入文件清单

- Spec: `spec/LSMES-663/spec.md`
- Plan: `spec/LSMES-663/plan.md`
- Workspace: `C:/Users/admin/workspace/AI-mes/.workspace/Readme.md`
- Repo rules: `AGENTS.md`

## 仓库与分支基线

| 仓库 | 执行分支 | 基线说明 | 备注 |
| --- | --- | --- | --- |
| `mes-ai-robot` | `feature/master/support-diagnosis-agent` | 用户明确指定在当前 feature 分支执行，HEAD `c09439e4ff83a2510e116bf26d9802eb9a5d19f9` | 未按 fixVersion 创建新工作分支；该偏差已由用户确认 |

## 代码变更子仓库清单

| 子仓库相对地址 | 任务分支 | 基线版本分支 | Jira | 变更摘要 |
| --- | --- | --- | --- | --- |
| `mes-ai-robot` | `feature/master/support-diagnosis-agent` | 用户指定当前 feature 分支 | `LSMES-663` | 增加诊断等级和证据分级，收紧历史/Graphify/gap 表达边界，完善 LLM prompt 与运行时输出，并补充回归测试。 |

## 任务执行明细

### 任务 1：扩展诊断响应模型

- 状态：完成
- 修改：
  - `models/support_diagnosis_models.py`
  - `tests/test_support_diagnosis_models.py`
- 结果：
  - 新增 `DiagnosisLevel = Literal["verified", "probable", "insufficient"]`。
  - `DiagnosisResponse` 新增 `diagnosis_level` 与 `evidence_grade`，默认保持向后兼容。
  - 增加默认值和显式赋值测试。

### 任务 2：在 EvidenceBundle 中计算证据等级

- 状态：完成
- 修改：
  - `services/evidence_bundle.py`
  - `tests/test_evidence_bundle.py`
- 结果：
  - `EvidenceBundle` 新增 `diagnosis_level`、`evidence_grade_reasons`。
  - `EvidenceBundleBuilder` 根据 log/sql 成功证据、Graphify 候选、历史案例与 gaps 计算 `verified/probable/insufficient`。
  - 覆盖 historical-only、only-gaps、Graphify+history+tool gaps、log/sql success 场景。

### 任务 3：调整 DiagnosisSynthesizer 的置信度与摘要策略

- 状态：完成
- 修改：
  - `services/diagnosis_synthesizer.py`
  - `tests/test_diagnosis_synthesizer.py`
- 结果：
  - Synthesizer 使用 EvidenceBundle 的诊断等级生成 `confidence`、`summary`、`evidence_grade`。
  - 历史案例与 Graphify 候选不再单独生成 verified 级诊断。
  - probable 场景输出“根因倾向”，并明确尚不能作为已验证结论。

### 任务 4：强化 LLM compact input 与最终 Prompt

- 状态：完成
- 修改：
  - `services/llm_summarizer.py`
  - `services/prompts/final_summary_prompt.py`
  - `tests/test_llm_summarizer.py`
- 结果：
  - LLM compact input 增加 `diagnosis_level` 与 `evidence_grade_reasons`。
  - Prompt 强制 LLM 服从诊断等级。
  - `sql_auth_failed`、`log_no_hits`、probable/insufficient 禁用“已确认根因”均有测试覆盖。

### 任务 5：在 Runtime Graph 中贯通等级输出

- 状态：完成
- 修改：
  - `services/diagnosis_runtime_graph.py`
  - `tests/test_diagnosis_runtime_graph.py`
  - `tests/test_diagnosis_runtime.py`
- 结果：
  - stream 的 synthesize step data 增加 `diagnosis_level` 和 `evidence_grade`。
  - final event 通过 `response.model_dump()` 自动携带新增字段。
  - LLM summary 覆盖正文时不覆盖后端诊断等级。

### 任务 6：收紧 Houyi / LogSearch gap 的下一步建议

- 状态：完成
- 修改：
  - `services/diagnosis_synthesizer.py`
  - `tests/test_diagnosis_synthesizer.py`
  - `tests/test_diagnosis_runtime_graph.py`
- 结果：
  - `sql_auth_failed` 明确建议重新登录 Houyi CLI 后执行只读模板。
  - `log_no_hits` 明确建议补充更准确时间、traceId/requestId 或服务名后重新检索日志。
  - LSMES-663 组合场景同时覆盖 Houyi 登录态和日志未命中建议。

### 任务 7：标记 Graphify 候选证据语义

- 状态：完成
- 修改：
  - `tools/graphrag_locator.py`
  - `tests/test_graphrag_locator.py`
- 结果：
  - Graphify 成功 evidence 增加 `reason_code=graph_candidates_found` 与 `candidate_only=True`。
  - Graphify gap 增加 `graph_no_keywords`、`graph_unavailable`、`graph_query_failed`、`graph_no_candidates` 等 reason_code。
  - Graphify-only 不会进入 verified 级别。

### 任务 8：接口响应兼容性测试

- 状态：完成
- 修改：
  - `tests/test_support_api.py`
  - `tests/test_support_diagnosis_stream.py`
- 结果：
  - 普通接口测试断言 `diagnosis_level` 默认字段存在。
  - stream final payload 测试断言 `diagnosis_level` 存在。
  - 前端默认 `allow_sql=true`、`allow_log_search=true` 行为未修改。

### 任务 9：补充 LSMES-663 端到端回归用例

- 状态：完成
- 修改：
  - `tests/test_diagnosis_runtime_graph.py`
  - `tests/test_llm_summarizer.py`
- 结果：
  - 覆盖输入 `今天上午 patientId:4 提交订单报错，提示 Data too long for column clinical_situation`。
  - mock 历史案例、Graphify 候选、`log_no_hits`、`sql_auth_failed`。
  - 断言结果为 `probable`，summary 不含“已确认根因”，next_actions 包含 Houyi 登录和日志重查建议。

### 任务 10：最终统一校验

- 状态：完成
- 命令：
  - `python -m unittest discover tests`
- 结果：
  - 116 tests passed。
  - 有一条 `StarletteDeprecationWarning` 和一条 LangGraph asyncio 慢任务日志，不影响测试结果。

## 测试与最终统一校验结果

| 验证项 | 命令 | 结果 |
| --- | --- | --- |
| 任务 1-3 局部验证 | `python -m unittest tests.test_support_diagnosis_models tests.test_evidence_bundle tests.test_diagnosis_synthesizer` | 21 tests passed |
| 任务 4-6 局部验证 | `python -m unittest tests.test_llm_summarizer tests.test_diagnosis_runtime_graph tests.test_diagnosis_runtime tests.test_diagnosis_synthesizer` | 29 tests passed |
| 任务 7-9 局部验证 | `python -m unittest tests.test_graphrag_locator tests.test_support_api tests.test_support_diagnosis_stream tests.test_diagnosis_runtime_graph tests.test_llm_summarizer tests.test_diagnosis_synthesizer` | 35 tests passed |
| 最终统一校验 | `python -m unittest discover tests` | 116 tests passed |

## 未完成项与后续建议

- 未修改前端默认 Houyi / 日志开启行为，符合用户确认约束。
- 未执行真实 Houyi / ES 查询，外部工具失败与未命中场景通过 fake/mock 覆盖。
- 可后续在真实环境补一次 `/api/support/diagnose/stream` 冒烟，确认 UI 展示文案符合预期。

## 追加修复：Houyi 订单表字段模板

- 触发背景：页面复测 `orderId:123456 clinical_situation too long` 时，Houyi 已登录且 CLI 配置正常，但 SQL 返回 `Unknown column 'patient_id' in 'field list'`。
- 根因：`ace_patients_visit_order` 模板字段与真实表结构不一致。真实字段为 `patients_id`、`visit_id`、`order_status`、`created_at`、`updated_at`，旧模板误用 `patient_id`、`status`、`create_time`、`update_time`。
- 修改：
  - 修正 `tools/houyi_query_templates.py` 中订单相关模板字段。
  - 新增 `visit_field_length_by_order_id` 模板，通过 `ace_patients_visit_order.visit_id` 关联 `ace_patients_visit.id` 验证 `clinical_situation` 字段长度。
  - 调整 `DiagnosisRuntimeGraph` 与兼容 `DiagnosisRuntime`：`orderId + clinical_situation` 优先走字段长度模板。
  - 修正 `HouyiTool.query_order_info` 的订单表字段。
- 真实 Houyi 验证：
  - SQL: `SELECT o.id AS order_id, o.patients_id, o.visit_id, CHAR_LENGTH(v.clinical_situation) AS field_length, v.clinical_situation FROM ace_patients_visit_order o LEFT JOIN ace_patients_visit v ON v.id = o.visit_id WHERE o.id = 123456`
  - 结果：查询成功，返回 `order_id=123456`、`patients_id=8451`、`visit_id=111904`、`field_length=0`。
- 回归验证：
  - `python -m unittest tests.test_houyi_query_templates tests.test_diagnosis_runtime_graph`：27 tests passed。
  - `python -m unittest discover tests`：119 tests passed。

## 追加修复：区分 SQL 观测值与根因确认

- 触发背景：修复 Houyi 字段后，真实接口返回 `field_length=0`，但最终 LLM 将 `sql_success` 误表达为“SQL 确认字段超限”。
- 根因：诊断链路把“Houyi 模板执行成功并返回行”与“SQL 已证明当前失败根因”混为一谈。
- 修改：
  - `HouyiCliClient` 保留 Houyi 返回的 `columns`，便于最终摘要看到字段含义。
  - `HouyiSQLVerifier` 对 `visit_field_length_by_*` 模板增加 `diagnostic_scope=field_length_observation`、`root_cause_confirmed=false` 和解释 guardrail。
  - `EvidenceBundleBuilder` 不再把 `root_cause_confirmed=false` 的 SQL evidence 作为根因 verified 依据。
  - `EvidenceLlmSummarizer` compact input 传递 SQL 观测字段、数据和 guardrail。
  - `FINAL_SUMMARY_PROMPT` 明确禁止将 `root_cause_confirmed=false` 写成 SQL 已证明字段超限或容量不足。
- 回归验证：
  - `python -m unittest tests.test_houyi_query_templates tests.test_llm_summarizer tests.test_evidence_bundle`：19 tests passed。
  - `python -m unittest discover tests`：120 tests passed。
