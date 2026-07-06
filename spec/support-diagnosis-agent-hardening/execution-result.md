# 技术支持 Agent 证据链增强执行结果

**Jira:** 无，本地任务 `support-diagnosis-agent-hardening`

**执行时间:** 2026-07-06

## 输入文件清单

- `spec/support-diagnosis-agent-hardening/spec.md`
- `spec/support-diagnosis-agent-hardening/plan.md`
- `C:/Users/admin/workspace/AI-mes/.workspace/Readme.md`
- `AGENTS.md`

## 仓库与分支基线

- 仓库：`code/mes-ai-robot`
- 执行分支：`feature/master/support-diagnosis-agent`
- 基线说明：本任务无 Jira/fixVersion，用户明确要求在当前 feature 分支继续；未按默认 skill 流程创建 `feature|bugfix/<fixVersion>/<jira>` 分支。
- 流程缺口：workspace 根目录缺少全局 `AGENTS.md`，已在 spec 中记录并继续执行。

## 代码变更子仓库清单

| 子仓库相对地址 | 任务分支 | 基线版本分支 | 关联 Jira | 变更摘要 |
| --- | --- | --- | --- | --- |
| `mes-ai-robot` | `feature/master/support-diagnosis-agent` | 用户指定当前 feature 分支 | 无 | 增强支持诊断证据链：扩展 clue/log plan 模型，增强 CaseBuilder 服务/API/字段抽取，修复 ES CLI query 与错误分类，新增 Houyi 字段长度模板，收紧历史案例召回，完善 EvidenceBundle 与 LLM guardrails。 |

## 任务执行明细

### 任务 1：扩展诊断模型与 reason_code 约定

**状态:** 完成

**变更:**
- `ExtractedClues` 增加 `api_names`、`raw_terms`。
- `LogSearchPlan` 增加 `service_api_keyword`、`business_keyword` 以及 index/search/nested/business 相关字段。
- 补充模型序列化测试。

**局部验证:**
- `python -m unittest tests.test_support_diagnosis_models` 通过。

### 任务 2：增强 CaseBuilder 的服务/API/字段抽取

**状态:** 完成

**变更:**
- 支持抽取 `ares-api` 等服务名。
- 支持抽取 `generateRegisterNo` 等 API/method 名。
- 支持 `baseInfo.clinicalSituation`、`clinicalSituation` 归一为 `clinical_situation`。
- 避免将 `fields.app` 等日志 path 字段误当作 SQL 字段。

**局部验证:**
- `python -m unittest tests.test_case_builder` 通过。

### 任务 3：修复 ES CLI adapter 的 profile 与查询错误分类

**状态:** 完成

**变更:**
- ES CLI `--query` 改为传内部 bool query，不再错误包顶层 `query`。
- CLI JSON `success:false` 会被识别为查询失败。
- cached profile 会先校验 mapping 可用性。
- 字段候选优先支持 `rest_message`、`app_name`、`fields.app`。

**局部验证:**
- `python -m unittest tests.test_elasticsearch_cli_adapter` 通过。

### 任务 4：增强 LogSearchPlanner 与 LogSearchNode

**状态:** 完成

**变更:**
- service + API/error 优先走 `service_api_keyword`。
- business anchor + keyword 走 `business_keyword`。
- 查询关键词组合纳入 API 名和业务锚点。
- 区分 `log_query_failed`、`log_query_too_broad`、`log_no_hits`。

**局部验证:**
- `python -m unittest tests.test_log_search` 通过。

### 任务 5：增加 Houyi 字段长度模板和适用性分类

**状态:** 完成

**变更:**
- 新增字段映射 `baseInfo.clinicalSituation/clinicalSituation/clinical_situation -> ace_patients_visit.clinical_situation`。
- 新增 `visit_field_length_by_patient_id`、`visit_field_length_by_visit_id`、`recent_visits_by_patient_id`、`orders_by_patient_id_recent`、`order_status_by_order_id` 模板。
- Runtime 中 `patient_id + field` 优先字段长度模板。
- 无业务锚点时返回 `sql_template_not_applicable`。

**局部验证:**
- `python -m unittest tests.test_houyi_query_templates tests.test_support_diagnosis_security` 通过。

### 任务 6：收紧历史案例召回与置信度计算

**状态:** 完成

**变更:**
- 过滤低信号时间/报错泛词。
- timeout 与 Data-too-long 按问题类型 gating。
- 历史案例不再单独推高到 high；Graphify + 历史但无 log/sql 时为 medium。

**局部验证:**
- `python -m unittest tests.test_diagnosis_store tests.test_diagnosis_synthesizer` 通过。

### 任务 7：调整 EvidenceBundle、LLM compact input 与 prompt

**状态:** 完成

**变更:**
- EvidenceBundle current_case 增加 `normalized_clues`。
- LLM compact input 保留关键 gap reason_code。
- prompt 明确区分 `log_query_failed`、`log_no_hits`、`sql_template_not_applicable`，并约束 Graphify 不能单独确认根因。

**局部验证:**
- `python -m unittest tests.test_evidence_bundle tests.test_llm_summarizer` 通过。

### 任务 8：Runtime 集成与 API 冒烟

**状态:** 完成

**变更:**
- Runtime 贯通新 Houyi 模板选择和 gap reason_code。
- 补充字段长度类、timeout 无业务锚点类集成测试。
- API 冒烟返回 `log_no_hits` 与 `sql_template_not_applicable`。

**局部验证:**
- `python -m unittest tests.test_diagnosis_runtime_graph tests.test_support_api` 通过。

### 任务 9：最终统一校验

**状态:** 完成

**验证结果:**
- `python -m unittest discover tests`
  - 结果：通过。
  - 明细：Ran 99 tests in 15.005s, OK。
- `python scripts\support_diagnosis_readiness.py`
  - 结果：通过。
  - 状态：`status=ok`。
  - 说明：`log_search_configured=false` 为 optional 状态，脚本未崩溃。
- FastAPI TestClient 冒烟：
  - `/health` 返回 200。
  - `/api/support/diagnose` 返回 200。
  - timeout 示例返回 gap reason_code：`log_no_hits`、`sql_template_not_applicable`。

## 未完成项与后续建议

- 当前未启动长期 uvicorn 后台服务；已使用 TestClient 完成 API 冒烟，避免留下额外进程。
- 日志 profile 的多 index partial success 与 nested query 只完成基础模型/适配能力，后续可继续扩展到更完整的多 index 查询执行策略。
- 线上日志是否真实命中仍依赖 ES CLI 实例配置和当前 profile；本次已避免将查询失败误判为 no hits。
- 如需前端展示更细证据状态，可后续在当前聊天 UI 底部增加轻量 evidence 状态条。
