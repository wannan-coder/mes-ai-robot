# Support Diagnosis Evidence Guardrails 执行结果

**Jira:** N/A，本次按本地 feature 目录执行

**执行时间:** 2026-07-06

**输入文件:**
- `spec/support-diagnosis-evidence-guardrails/spec.md`
- `spec/support-diagnosis-evidence-guardrails/plan.md`
- `.workspace/Readme.md`

## 仓库与分支基线

- 子仓库: `mes-ai-robot`
- 路径: `code/mes-ai-robot`
- 执行分支: `feature/master/support-diagnosis-agent`
- 基线说明: 用户确认无需 Jira key / fixVersion，继续在当前 feature 分支执行。
- 工作区说明: 执行前已有本 feature 相关未提交改动；本次未执行 stash，未切换分支。

## 代码变更子仓库清单

| 子仓库相对地址 | 任务分支 | 基线版本分支 | Jira | 变更摘要 |
| --- | --- | --- | --- | --- |
| `mes-ai-robot` | `feature/master/support-diagnosis-agent` | N/A | N/A | 修复实体抽取、诊断记忆污染、Graphify 无向图兼容、日志/Houyi reason_code、EvidenceBundle 与 LLM 最终总结约束，并补充单元与冒烟验证。 |

## 任务执行明细

### 任务 1：修复 CaseBuilder 实体与时间抽取

状态: 完成

结果:
- `patientId:4` 不再误抽成 `trace_id=4`。
- `patientId444` 可抽成 `patient_id=444`。
- `traceId:abc123` 仍可抽成 `trace_id=abc123`。
- `今天上午 patientId:4...` 只抽取 `time_window=今天上午`。

验证:
- `python -m unittest tests.test_case_builder tests.test_support_diagnosis_models`
- 结果: 通过，10 tests OK。

### 任务 2：定义结构化线索模型并保持 API 兼容

状态: 完成

结果:
- 新增 `ClueValue`、`TimeWindow`、`ExtractedClues`、`LogSearchPlan`。
- `InvestigationCase` 新增 `clues` 字段，同时保留 `entities`。
- `CaseBuilder` 同时输出旧 `entities` 和新 `clues`。

验证:
- `python -m unittest tests.test_case_builder tests.test_support_diagnosis_models`
- 结果: 通过，10 tests OK。

### 任务 3：降噪 DiagnosisMemory 召回

状态: 完成

结果:
- `DiagnosisStore.search_similar_cases()` 不再匹配旧 `response_json`。
- `DiagnosisMemory` evidence 使用中性 summary。
- historical memory evidence 增加 `historical_only`、`matched_reason`、`root_cause_pattern`。

验证:
- `python -m unittest tests.test_diagnosis_store tests.test_diagnosis_runtime_graph`
- 结果: 通过，11 tests OK。

### 任务 4：引入 EvidenceBundle 分类层

状态: 完成

结果:
- 新增 `services/evidence_bundle.py`。
- 将 evidence 分类为 `verified_evidence`、`historical_evidence`、`gaps`。
- `current_case.authoritative_entities` 优先使用结构化 clues。

验证:
- `python -m unittest tests.test_evidence_bundle tests.test_llm_summarizer tests.test_diagnosis_runtime_graph`
- 结果: 通过，11 tests OK。

### 任务 5：抽出最终总结 Prompt 并约束 LLM 输入

状态: 完成

结果:
- 新增 `services/prompts/final_summary_prompt.py`。
- `EvidenceLlmSummarizer` 改为接收 compact EvidenceBundle。
- compact 阶段限制每条 evidence 内容，避免 Graphify 大 content 淹没 SQL/历史/gap。
- historical evidence 中的历史业务 ID 在传给 LLM 前脱敏。

验证:
- `python -m unittest tests.test_llm_summarizer`
- 结果: 通过，2 tests OK。

### 任务 6：实现 LogSearchPlan 和日志默认时间策略

状态: 完成

结果:
- 新增 `services/log_search_plan.py`。
- 日志查询计划支持 `trace_exact`、`request_exact`、`keyword_time`、`service_keyword`。
- 无时间无 trace 时默认最近 2 小时。
- 有 trace/request 但无时间时默认最近 24 小时。
- `LogSearchNode` 返回明确 reason_code: `log_disabled`、`log_profile_missing`、`log_query_too_broad`、`log_query_failed`、`log_no_hits`。

验证:
- `python -m unittest tests.test_log_search tests.test_elasticsearch_cli_adapter`
- 结果: 通过，7 tests OK。

### 任务 7：细分 Houyi evidence reason_code

状态: 完成

结果:
- Houyi evidence 增加 `sql_disabled`、`sql_template_missing`、`sql_auth_failed`、`sql_no_rows`、`sql_success`。
- 认证失败会映射为 `sql_auth_failed`。
- 空结果会映射为 `sql_no_rows`，不再伪装为数据库已验证。

验证:
- `python -m unittest tests.test_houyi_query_templates tests.test_houyi_cli_adapter`
- 结果: 通过，7 tests OK。

### 任务 8：更新 runtime 汇总与前端最小展示语义

状态: 完成

结果:
- `DiagnosisSynthesizer` 根据 reason_code 生成更准确 next_actions。
- `log_no_hits` 提示补充更准确时间、traceId 或服务名后重新检索。
- `sql_auth_failed` 提示重新登录 Houyi CLI。
- 前端 `static/index.html` 增加最小证据状态展示。

验证:
- `python -m unittest tests.test_log_search tests.test_elasticsearch_cli_adapter tests.test_houyi_query_templates tests.test_houyi_cli_adapter tests.test_diagnosis_synthesizer tests.test_diagnosis_runtime_graph`
- 结果: 通过，27 tests OK。

### 任务 9：端到端问题用例验证

状态: 完成

结果:
- 新增 runtime graph 用例覆盖 `patientId:4` 与历史 `patientId:1` 污染场景。
- 验证当前 case 保存后 `patient_id=4`，且不包含误抽 `trace_id=4`。
- 验证 summary 不出现“当前 patientId:1”。
- 验证 `log_no_hits` 时 next_action 是重新检索日志，而不是开启日志。

验证:
- `python -m unittest tests.test_diagnosis_runtime_graph tests.test_support_diagnosis_mvp tests.test_support_api`
- 结果: 通过，13 tests OK。

### 任务 10：最终统一校验

状态: 完成

全量单测:
- Run: `python -m unittest discover tests`
- Result: 通过，80 tests OK。

健康检查:
- Run: `TestClient(app).get('/api/support/diagnose/health')`
- Result: `status=ok`
- 配置状态:
  - LLM: configured
  - Houyi CLI: configured
  - ES CLI: configured, profile discovered
  - Graphify: graph exists, status ok

真实诊断冒烟:
- 输入: `今天上午 patientId:4 提交订单报错，提示 Data too long for column clinical_situation`
- Result: HTTP 200
- Case: `case-20260706194621-002892`
- Evidence:
  - `Graphify`: graph evidence
  - `LogSearch`: `log_no_hits`
  - `Houyi`: `sql_success`
- Summary 检查:
  - 不包含历史 `patientId:1`
  - 正确说明 Houyi SQL 已执行并返回 1 行
  - 正确说明日志查询未命中，为证据缺口

## 最终校验结果

| 校验项 | 结果 |
| --- | --- |
| CaseBuilder 局部测试 | 通过 |
| Diagnosis memory 局部测试 | 通过 |
| EvidenceBundle / LLM prompt 测试 | 通过 |
| LogSearch / ES adapter 测试 | 通过 |
| Houyi 模板 / CLI adapter 测试 | 通过 |
| Runtime / API / MVP 测试 | 通过 |
| 全量 unittest | 通过，80 tests OK |
| Health 冒烟 | 通过 |
| 真实诊断冒烟 | 通过 |

## 未完成项与后续建议

- `LlmClueNormalizer` 和 `LOG_PLAN_PROMPT` 仍按 spec 作为 P1/P2，当前初版使用规则型 `LogSearchPlanner`。
- Houyi 当前 `visit_by_patient_id` 模板能证明患者就诊记录存在，但不能直接验证 `clinical_situation` 字段长度；后续可增加更精确的字段长度模板触发策略。
- Graphify 当前能返回 graph evidence，但候选模块仍偏宽；后续可结合服务名、接口路径或代码图谱 label 做排序降噪。
- `ls-executing-plans` 标准流程要求 Jira key 和自动提交；本次按用户要求以本地 feature 目录执行，未自动 commit。

