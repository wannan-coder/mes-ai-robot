# 技术支持 Agent 证据链增强实施计划

**Jira:** 无，本地任务 `support-diagnosis-agent-hardening`

**目标：** 增强技术支持 Agent 的证据链可靠性，使日志、Houyi、Graphify、历史案例和 LLM 输出能够清楚区分已验证证据、历史参考、查询失败和证据缺口。

**范围边界：** P0 只修改 `mes-ai-robot`。实现 ES CLI 查询真实命中能力、Houyi 字段长度模板、服务名/API/字段抽取、历史案例降噪、EvidenceBundle 与最终表达约束。不允许 LLM 自由生成 SQL 或 ES DSL，不修改业务后端仓库，不做复杂多轮自动调查闭环。

**仓库与分支基线：**
- `mes-ai-robot`: `feature/master/support-diagnosis-agent`（用户指定；本任务无 Jira/fixVersion，未切换到 `origin/rc-dev/*`）

**技术路径：** 先扩展结构化 clue 与 plan 模型，再增强 CaseBuilder 抽取能力。随后修复 ES CLI adapter 的 profile、query shape 和错误分类，补齐 LogSearchPlanner 的服务/API/嵌套字段查询计划。再增加 Houyi 白名单字段映射与字段长度模板，最后收紧历史案例召回和最终 LLM 输入/输出约束。每个任务只做局部验证，全量回归放到最后统一执行。

---

## 前置记录

- 已读取 `C:/Users/admin/workspace/AI-mes/.workspace/Readme.md`。
- 已读取 `C:/Users/admin/workspace/AI-mes/code/mes-ai-robot/AGENTS.md`。
- 已读取 `C:/Users/admin/workspace/AI-mes/code/mes-ai-robot/spec/support-diagnosis-agent-hardening/spec.md`。
- 当前工作区存在未提交的 `spec/support-diagnosis-agent-hardening/`，这是本次计划输入与输出，不执行 stash。
- workspace 根目录缺少全局 `AGENTS.md`，延续 spec 中记录的流程缺口。

---

### 任务 1：扩展诊断模型与 reason_code 约定

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `models/support_diagnosis_models.py`
- Modify: `tests/test_support_diagnosis_models.py`

**步骤 1：实现改动**
- 在 `ExtractedClues` 中增加 `api_names`、`raw_terms` 字段，保持默认空列表以兼容旧调用。
- 扩展 `LogSearchPlan.mode`，加入 `service_api_keyword`、`business_keyword`。
- 如需要，增加 `index_patterns`、`business_terms`、`search_fields`、`nested_paths` 字段，默认空列表，避免破坏现有实例化。
- 在测试中覆盖新增字段默认值和序列化行为。

**步骤 2：补充/更新测试**
- 新增模型测试：空 `ExtractedClues` 能正常创建。
- 新增模型测试：`LogSearchPlan(mode="service_api_keyword")` 可创建并 dump。
- 确认旧测试中 `keyword_time`、`trace_exact` 仍可用。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_support_diagnosis_models`
- Expected: 模型相关测试全部通过。

**完成标准：**
- 新 clue/plan 字段具备向后兼容默认值。
- 不需要修改所有旧调用点也能通过模型测试。

---

### 任务 2：增强 CaseBuilder 的服务/API/字段抽取

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `services/case_builder.py`
- Modify: `tests/test_case_builder.py`

**步骤 1：实现改动**
- 增加服务名抽取，支持 `ares-api`、`ares-openapi`、`ares-assistantapi`、`ares-console-center` 等 `applog_` 服务命名风格。
- 增加 API/method 名抽取，支持 `generateRegisterNo` 这类 camelCase 方法名，并写入 `clues.api_names`。
- 增加外部字段归一逻辑：`baseInfo.clinicalSituation`、`clinicalSituation`、`clinical_situation` 归一到可用于 Houyi 映射的字段线索。
- 避免把日志 path 字段如 `fields.app`、`kubernetes.labels.app` 当成 SQL 字段。
- 保留已有修复：`patientId:4` 不得误抽成 `trace_id=4`。

**步骤 2：补充/更新测试**
- 输入 `ares-api generateRegisterNo timeout threshold 10 sec`，期望抽出 service、api_name、timeout。
- 输入 `baseInfo.clinicalSituation 保存失败`，期望字段线索包含可映射值。
- 输入 `查 ares-api fields.app=ares-api 的 timeout 日志`，期望 `fields.app` 不进入 SQL 字段候选。
- 输入 `patientId:4`，期望只有 patient_id，不产生 trace_id。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_case_builder`
- Expected: CaseBuilder 测试全部通过。

**完成标准：**
- 常见服务名、API 名、字段名、错误关键词可被结构化抽取。
- 日志字段 path 与业务字段不会混淆。

---

### 任务 3：修复 ES CLI adapter 的 profile 与查询错误分类

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `tools/elasticsearch_cli_adapter.py`
- Modify: `tests/test_elasticsearch_cli_adapter.py`

**步骤 1：实现改动**
- 调整 `_build_query()`，传给 ES CLI 的 `--query` 为内部 query，不再额外包顶层 `query`。
- 在 `_run_json()` 中识别 JSON `success:false`，即使进程 exit code 为 0 也抛出或返回可分类错误。
- 加入 cached profile 校验：缓存 index 不存在或 mapping 不可用时视为 stale，触发 rediscover 或返回 profile gap。
- 扩展字段候选优先级，优先识别 `rest_message`、`app`、`app_name`、`fields.app` 等真实日志字段。
- 为 path 字段读取保留 `_nested()` 能力，避免只能读取顶层字段。

**步骤 2：补充/更新测试**
- mock runner 返回 `success:false`，期望 adapter 抛错，LogSearch 层可转成 `log_query_failed`。
- mock `_build_query()` 输出不含错误顶层 `query`。
- mock stale profile 指向不存在 index，期望重新 discover 或不误报 no hits。
- mock mapping 含 `rest_message/app_name/fields.app`，期望 profile 字段选择正确。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_elasticsearch_cli_adapter`
- Expected: ES adapter 测试全部通过。

**完成标准：**
- ES 查询错误不会再被吞成 no hits。
- 真实 applog 字段能被 profile 探测优先选中。

---

### 任务 4：增强 LogSearchPlanner 与 LogSearchNode 的计划和降级

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `services/log_search_plan.py`
- Modify: `tools/log_search.py`
- Modify: `tests/test_log_search.py`
- Modify: `tests/test_diagnosis_runtime_graph.py`

**步骤 1：实现改动**
- `LogSearchPlanner.plan()` 支持 `service_api_keyword`：当 service + API/error keyword 存在时优先走该模式。
- 支持 `business_keyword`：当有 patient/order/visit 等业务锚点和关键词时使用。
- 优化默认时间窗口：trace/request 无时间默认最近 24 小时；无 trace 且无时间默认最近 2 小时并低置信；`今天上午` 按当天上午表达。
- `LogSearchNode.collect()` 区分 `log_query_failed`、`log_no_hits`、`log_query_too_broad`。
- 如实现多步降级，记录每一步 plan 到 evidence content，避免 LLM 误解查询范围。

**步骤 2：补充/更新测试**
- service + api + timeout 走 `service_api_keyword`。
- traceId + 无时间走 `trace_exact` 和最近 24 小时。
- 无时间无 trace 走最近 2 小时低置信。
- adapter 抛错时返回 `log_query_failed`，不返回 `log_no_hits`。
- 空关键词且无 trace/request 时返回 `log_query_too_broad`。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_log_search`
- Expected: 日志规划和 LogSearchNode 测试全部通过。

**完成标准：**
- 日志 evidence 能准确表达查询失败、查询过宽、查询成功但无命中。
- 服务/API 类问题不再退化为过宽 keyword_time 查询。

---

### 任务 5：增加 Houyi 字段长度模板和模板适用性分类

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `tools/houyi_query_templates.py`
- Modify: `services/diagnosis_runtime_graph.py`
- Modify: `services/diagnosis_runtime.py`
- Modify: `tests/test_houyi_query_templates.py`
- Modify: `tests/test_diagnosis_runtime_graph.py`
- Modify: `tests/test_support_diagnosis_security.py`

**步骤 1：实现改动**
- 增加字段白名单映射，支持 `baseInfo.clinicalSituation`、`clinicalSituation`、`clinical_situation` 映射到 `ace_patients_visit.clinical_situation`。
- 新增模板 `visit_field_length_by_patient_id`，查询 patient 最近就诊记录的字段长度和必要上下文。
- 新增模板 `visit_field_length_by_visit_id`。
- 如成本可控，新增 `recent_visits_by_patient_id`、`orders_by_patient_id_recent`、`order_status_by_order_id`。
- 调整 `_houyi_template()`：`patient_id + field` 优先字段长度模板；`visit_id + field` 优先 visit 字段长度模板。
- timeout 等无业务锚点场景返回 `sql_template_not_applicable`，不表达为数据库失败。

**步骤 2：补充/更新测试**
- `patient_id + clinical_situation` 选择字段长度模板。
- `visit_id + clinical_situation` 选择字段长度模板。
- 外部字段映射不到时返回 `sql_template_missing` 或 gap。
- timeout 无业务锚点时返回 `sql_template_not_applicable`。
- 安全测试确认模板仍不允许自由表名、自由字段名。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_houyi_query_templates tests.test_support_diagnosis_security`
- Expected: Houyi 模板与安全测试通过。

**完成标准：**
- 字段长度类问题可以直接产出字段长度 SQL evidence。
- 模板不适用与查询失败在 reason_code 上可区分。

---

### 任务 6：收紧历史案例召回与置信度计算

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `services/diagnosis_store.py`
- Modify: `services/diagnosis_runtime_graph.py`
- Modify: `services/diagnosis_synthesizer.py`
- Modify: `tests/test_diagnosis_store.py`
- Modify: `tests/test_diagnosis_synthesizer.py`
- Modify: `tests/test_diagnosis_runtime_graph.py`

**步骤 1：实现改动**
- 在 `DiagnosisStore.search_similar_cases()` 中过滤泛词，如 `今天`、`上午`、`失败`、`报错` 等低信号 token。
- 增加问题类型 gating：`Data too long` 只匹配字段/数据库容量类；`timeout/超时` 只匹配超时/调用链类。
- `_similar_case_evidence()` 增加或保留 `historical_only=true`，必要时加入 `reason_code=memory_matched_pattern`。
- 调整 `DiagnosisSynthesizer._confidence()`：只有 historical_case 不应把置信度推到 high；Graphify 无 log/sql 支撑时最高 medium。

**步骤 2：补充/更新测试**
- timeout 查询不召回 Data too long 历史案例。
- 只有泛词命中不召回。
- 历史案例仍能在同问题类型下召回。
- 只有历史 evidence 时置信度不为 high。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_diagnosis_store tests.test_diagnosis_synthesizer`
- Expected: 记忆召回与置信度测试通过。

**完成标准：**
- 历史案例只能作为同类型模式参考。
- 历史案例不会单独制造高置信根因。

---

### 任务 7：调整 EvidenceBundle、LLM compact input 与最终表达约束

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `services/evidence_bundle.py`
- Modify: `services/llm_summarizer.py`
- Modify: `services/prompts/final_summary_prompt.py`
- Modify: `tests/test_evidence_bundle.py`
- Modify: `tests/test_llm_summarizer.py`

**步骤 1：实现改动**
- 在 `EvidenceBundle.current_case` 中补充 normalized clues，例如 service、api_names、fields、error_keywords。
- 在 compact evidence 中保留关键 reason_code：`log_query_failed`、`log_no_hits`、`sql_template_not_applicable`、`sql_success` 等。
- prompt 明确区分查询失败、查询无命中、模板不适用。
- prompt 明确 Graphify 候选不是根因确认，历史案例不能替代当前证据。

**步骤 2：补充/更新测试**
- LLM 输入中能看到 `log_query_failed` 与 `log_no_hits` 的差异。
- `sql_template_not_applicable` 不被压缩丢失。
- `current_case` 包含 service/API/field clues。
- 历史 evidence 中业务 ID 继续脱敏。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_evidence_bundle tests.test_llm_summarizer`
- Expected: EvidenceBundle 和 LLM summarizer 测试通过。

**完成标准：**
- LLM 收到的是分类清楚、reason_code 完整的 EvidenceBundle。
- prompt 能约束最终回复不把 gap 写成已验证事实。

---

### 任务 8：补齐 Runtime 集成和 API 冒烟测试

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `services/diagnosis_runtime_graph.py`
- Modify: `api/support.py`
- Modify: `tests/test_diagnosis_runtime_graph.py`
- Modify: `tests/test_support_api.py`
- Modify: `tests/test_support_diagnosis_mvp.py`

**步骤 1：实现改动**
- 将前面任务的 plan/evidence/reason_code 贯穿到 runtime graph。
- 确认 LogSearch、Houyi、Graphify 不可用时仍返回 gap，不中断主流程。
- 如 API 响应中已有 evidence，确认新 reason_code 可透出到前端现有消息。
- 前端 P0 不新增复杂 UI；如后端已返回 evidence 状态，保持现有对话可读。

**步骤 2：补充/更新测试**
- 字段长度类输入：期望 Houyi 选择字段长度模板。
- timeout 日志类输入：期望 LogSearch 走 service/API 计划，Houyi not applicable，历史 Data too long 不进入参考。
- trace 精确定位类输入：期望 LogSearch 走 trace_exact。
- 工具失败类输入：期望 response 正常返回并包含 gap。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_diagnosis_runtime_graph tests.test_support_api`
- Expected: Runtime 与 API 集成测试通过。

**完成标准：**
- 主要问题族可通过 runtime 形成正确 evidence。
- API 响应中不再混淆日志无命中、日志失败、Houyi 不适用。

---

### 任务 9：最终统一校验

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Test: `tests/`
- Test: `scripts/support_diagnosis_readiness.py`

**步骤 1：执行全量单测**
- Run: `python -m unittest discover tests`
- Expected: 全量 unittest 通过。

**步骤 2：执行诊断健康检查**
- Run: `python scripts/support_diagnosis_readiness.py`
- Expected: 输出诊断依赖状态；不可用依赖应被标记为 readiness gap，而不是脚本崩溃。

**步骤 3：本地服务冒烟**
- Run: `python -m uvicorn api.main:app --host 127.0.0.1 --port 8000`
- Expected: 服务可启动，`/health` 和 support diagnosis API 可响应。

**步骤 4：手工验证输入**
- 输入：`帮我核对 patientId:73657 最近就诊记录的 clinical_situation 字段长度`
- Expected: Houyi 走字段长度模板，日志缺口不被表达成根因。
- 输入：`今天上午 ares-api 请求门诊流水号接口 generateRegisterNo 超时，提示 timeout threshold 10 sec`
- Expected: LogSearch 使用 service/API 计划，Houyi 表达为模板不适用或缺业务锚点。
- 输入：`traceId=abc123 今天上午接口 timeout`
- Expected: LogSearch 使用 trace_exact，未命中时表达为当前条件未命中。

**完成标准：**
- 全量测试通过，或失败项均有明确定位。
- 本地服务可启动。
- 三类核心冒烟输入的 evidence 状态与最终表达符合 spec 验收标准。

---

## 执行交接

- 选项 1：当前会话后续按任务逐条实现。
- 选项 2：在新会话中基于本 plan 执行。

本计划不包含 commit 步骤，不自动触发执行类 skill，不执行 Jira 附件上传。
