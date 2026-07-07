# 技术支持诊断报告增强实施计划

**Jira:** LSMES-663

**目标：** 在现有可信度硬化、流式输出和 Markdown 渲染基础上，新增统一 `DiagnosisReport` 展示层，让网页端和企微端都能展示更完整的技术支持诊断报告，包括日志命中详情、历史参考案例、可立即处理、根因验证路径、长期修复建议和证据缺口。

**范围边界：** 仅修改 `mes-ai-robot`。不修改 `ls-wb`、`dentalx-backend` 等业务仓库；不改变前端默认 `allow_sql=true` / `allow_log_search=true`；不让 LLM 自由决定报告结构；不展示历史案例中的 patientId/orderId/traceId/requestId 具体值；不做多轮自动追查闭环；不包含 commit 或推送步骤。

**仓库与分支基线：**
- `mes-ai-robot`: `feature/master/support-diagnosis-agent`（用户确认继续在当前 feature 分支执行；当前 HEAD `73018a7 [LSMES-663] 【AICODING】 增强诊断证据规划与受控 Houyi 多轮调查`）

**技术路径：** 先扩展响应模型，新增 `ReportItem` 和 `DiagnosisReport`，保持旧 API 字段兼容。随后新增 `DiagnosisReportBuilder`，把现有 evidence 转成统一的用户可读报告。再把 report 接入 `DiagnosisSynthesizer` / runtime final response，并分别改造网页端和企微端优先渲染 report。最后补齐模型、report builder、API/stream、网页静态和企微 formatter 测试，并执行全量 unittest。

---

## 前置记录

- 已读取工作区仓库清单：`C:/Users/admin/workspace/AI-mes/.workspace/Readme.md`。
- 已读取目标仓库规范：`AGENTS.md`。
- 已读取设计文档：`spec/LSMES-663/spec.md`。
- 当前用户确认的实现基线为 `feature/master/support-diagnosis-agent`，不切换 detached 分支。
- 当前工作区已有 `spec/LSMES-663/spec.md` 的追加设计修改，本计划基于该追加设计生成。

## 任务拆分

### 任务 1：扩展诊断报告响应模型

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `models/support_diagnosis_models.py`
- Test: `tests/test_support_diagnosis_models.py`

**步骤 1：实现改动**
- 新增 `ReportItem` Pydantic 模型。
- 新增 `DiagnosisReport` Pydantic 模型。
- 在 `DiagnosisResponse` 中新增可选字段 `report: DiagnosisReport | None = None`。
- 保持 `summary/confidence/diagnosis_level/evidence/next_actions` 等旧字段不变。
- 确保 `ReportItem.metadata` 和各 report list 字段使用 `default_factory`。

**步骤 2：补充/更新测试**
- 测试 `DiagnosisReport` 默认值和空列表默认值。
- 测试 `DiagnosisResponse` 不传 `report` 时保持兼容。
- 测试 `DiagnosisResponse(report=...)` 可序列化，且 `model_dump()` 中包含 report。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_support_diagnosis_models`
- Expected: 模型测试通过，新增字段不影响既有模型构造。

**完成标准：**
- API response 模型支持 `report`。
- 旧调用方不传 `report` 不会失败。

### 任务 2：新增 DiagnosisReportBuilder

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Create: `services/diagnosis_report_builder.py`
- Test: `tests/test_diagnosis_report_builder.py`

**步骤 1：实现改动**
- 新增 `DiagnosisReportBuilder.build(response: DiagnosisResponse) -> DiagnosisReport`。
- 根据 `response.summary`、`response.diagnosis_level`、`response.evidence`、`response.next_actions` 构建 report。
- 结论生成时拦截内部摘要：
  - `Found N diagnostic log hits`
  - `已验证证据显示：Found N diagnostic log hits`
- 将上述内部摘要转换为中文可读结论。
- 将 `log/sql/graph/historical_case/gap` evidence 分别映射到对应 report 区块。
- 增加通用文本清洗和历史业务 ID 脱敏方法。

**步骤 2：补充/更新测试**
- log hit 场景生成 `verified_evidence`，且 conclusion 不包含 `Found N diagnostic log hits`。
- probable 场景 conclusion 包含“根因倾向/初步判断/尚未完成验证”语义。
- insufficient 场景 conclusion 聚焦补充线索。
- 历史 evidence 中出现的 `patientId/orderId/traceId/requestId` 被脱敏。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_diagnosis_report_builder`
- Expected: report builder 单测通过。

**完成标准：**
- 不依赖 LLM 即可生成可读 `DiagnosisReport`。
- 内部英文 evidence summary 不会出现在 report conclusion。

### 任务 3：展开日志命中与查询策略

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `services/diagnosis_report_builder.py`
- Test: `tests/test_diagnosis_report_builder.py`

**步骤 1：实现改动**
- 在 `DiagnosisReportBuilder` 中实现 log evidence 详情转换。
- 从 `content.hits` 提取最多 3 条日志。
- 每条日志展示时间、服务、traceId/requestId 和日志摘要。
- 从 `content.attempts` 提取首个命中查询，展示服务、关键词、traceId/requestId、时间窗。
- 如果 attempts 多于 1，展示已执行 fallback 查询轮数。
- 对 `log_context_found` 或 `root_cause_confirmed=false` 明确写成上下文日志，不写成根因已验证。

**步骤 2：补充/更新测试**
- 构造含 4 条 hits 和 14 轮 attempts 的 log evidence。
- 断言 report 展示最多 3 条日志详情。
- 断言 report 展示命中查询条件和 fallback 轮数。
- 断言不输出 raw JSON 和内部 reason_code。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_diagnosis_report_builder`
- Expected: 日志命中详情测试通过。

**完成标准：**
- 网页端和企微端可通过 report 看到日志命中详情。
- 用户不再只看到 `Found 4 diagnostic log hits`。

### 任务 4：展开历史参考案例与脱敏

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `services/diagnosis_report_builder.py`
- Test: `tests/test_diagnosis_report_builder.py`

**步骤 1：实现改动**
- 支持 JSON 历史案例 evidence：
  - `content.case.case_key`
  - `content.case.title`
  - `content.case.root_cause`
  - `content.case.temporary_solution`
  - `content.case.related_code`
- 支持知识库历史案例 evidence：
  - `content.source_key`
  - `content.content_preview`
  - `supports`
- 最多展示 3 条历史参考案例。
- 对历史内容中的 `patientId/orderId/traceId/requestId` 具体值脱敏。
- 明确标注历史案例仅代表相似模式，不代表当前问题已验证。

**步骤 2：补充/更新测试**
- 使用 `DEN-26993` 样例构造 historical evidence。
- 断言 report 展示 title、root_cause、temporary_solution、related_code。
- 构造含历史 patientId/orderId/traceId 的案例，断言具体值被脱敏。
- 断言最多展示 3 条历史参考。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_diagnosis_report_builder`
- Expected: 历史案例详情和脱敏测试通过。

**完成标准：**
- 相似案例不再只显示数量。
- report 既具体又不泄露历史业务 ID。

### 任务 5：生成处理建议、验证路径和长期修复建议

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `services/diagnosis_report_builder.py`
- Test: `tests/test_diagnosis_report_builder.py`

**步骤 1：实现改动**
- 基于 `response.evidence`、`response.next_actions` 和关键词生成三个建议区：
  - `immediate_actions`
  - `verification_steps`
  - `long_term_fixes`
- 对 `Data too long / clinical_situation` 场景增加：
  - 缩短临床情况后重试。
  - 用 Houyi 字段长度模板验证当前业务记录。
  - 评估字段扩容、前端字数限制、服务端入参校验。
- 对 `external_api_timeout / generateRegisterNo / timeout` 场景增加：
  - 查看命中日志异常栈、耗时字段、上游返回码和重试记录。
  - 按 traceId/requestId 追踪同一次调用链。
  - 检查 HTTP client 超时、连接池、重试/降级、上游接口耗时监控。
- 将 gap reason_code 映射到 `evidence_gaps` 和 `required_inputs`。

**步骤 2：补充/更新测试**
- Data too long 场景包含立即处理、字段验证、长期修复建议。
- timeout 场景包含日志/APM/HTTP client/上游接口建议。
- `sql_not_primary_path` 进入 evidence_gaps，并要求补充业务锚点。
- `log_no_hits` 进入 evidence_gaps，并要求补充 traceId/requestId/准确时间窗。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_diagnosis_report_builder`
- Expected: 建议生成和 gap 映射测试通过。

**完成标准：**
- 报告包含“可立即处理 / 根因验证路径 / 长期修复建议”。
- 建议不再只是泛泛的下一步动作。

### 任务 6：在诊断链路中填充 report

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `services/diagnosis_synthesizer.py`
- Modify: `services/diagnosis_runtime_graph.py`
- Test: `tests/test_diagnosis_synthesizer.py`
- Test: `tests/test_diagnosis_runtime_graph.py`

**步骤 1：实现改动**
- 在 `DiagnosisSynthesizer.synthesize()` 返回前构建 `response.report`。
- 如需避免循环依赖，允许在 runtime `_synthesize()` 中 LLM summary 覆盖后重新构建 report。
- LLM 成功覆盖 `response.summary` 后，不覆盖后端 `diagnosis_level/evidence_grade`，并保持 report 与最终 summary 一致。
- report 构建异常时捕获异常并保留旧 response，不中断诊断。
- stream final event 通过 `response.model_dump()` 自动携带 report。

**步骤 2：补充/更新测试**
- Synthesizer 输出包含 `report`。
- LLM summary 覆盖后 final response 仍包含 report。
- report builder 异常时仍返回 response。
- 流式 final event data 包含 `report`。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_diagnosis_synthesizer tests.test_diagnosis_runtime_graph`
- Expected: report 贯通普通和流式诊断链路。

**完成标准：**
- 普通接口和流式接口均可返回 report。
- report 构建失败不会影响主诊断链路。

### 任务 7：前端优先渲染 report

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `static/index.html`
- Test: `tests/test_support_api.py`
- Test: `tests/test_support_diagnosis_stream.py`

**步骤 1：实现改动**
- 新增前端 `renderReport(report)`。
- 有 `data.report` 时，`renderFinal()` 使用 `renderReport(data.report)`。
- 无 report 时 fallback 当前 `render(data)`。
- report Markdown 展示顺序：
  - 诊断结论
  - 判断状态
  - 已验证证据
  - 历史参考案例
  - 候选代码路径
  - 可立即处理
  - 根因验证路径
  - 长期修复建议
  - 证据缺口
  - 需要补充的信息
- 对 ReportItem 使用 `title/detail/source` 组织 Markdown，避免直接 dump JSON。

**步骤 2：补充/更新测试**
- 静态检查 `static/index.html` 包含 `renderReport`。
- TestClient 或现有 API fake response 中包含 report，断言接口 shape 不破坏旧字段。
- stream final payload 中包含 report 时前端相关脚本存在。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_support_api tests.test_support_diagnosis_stream`
- Expected: API 和 stream 测试通过，静态文件检查通过。

**完成标准：**
- 网页端不再只显示 `summary + 证据状态 + 下一步建议`。
- 有 report 时展示完整技术支持诊断报告。

### 任务 8：企微优先渲染 report

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `services/wechat_output_formatter.py`
- Test: `tests/test_wechat_output_formatter.py`

**步骤 1：实现改动**
- 在 `format_response()` 和 `format_markdown_response()` 中优先检测 `response.report`。
- 有 report 时按企微压缩结构输出：
  - 诊断结论
  - 已验证证据
  - 历史参考
  - 处理建议
  - 证据缺口
- “处理建议”合并 `immediate_actions`、`verification_steps`、`long_term_fixes`。
- 复用现有 `split_blocks()` 和 `markdown_to_plain()` 控制消息长度。
- 无 report 时 fallback 现有 formatter 逻辑。

**步骤 2：补充/更新测试**
- 构造带 report 的 response，断言企微输出包含历史案例详情、日志命中详情和处理建议。
- 断言不出现 `Found N diagnostic log hits`。
- 断言历史业务 ID 被脱敏。
- 构造无 report response，断言旧逻辑仍可用。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_wechat_output_formatter`
- Expected: 企微 report 渲染和 fallback 测试通过。

**完成标准：**
- 企微端与网页端共用同一 report 数据源。
- 企微输出更像技术支持报告且不泄露历史业务 ID。

### 任务 9：接口与端到端回归

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `tests/test_support_api.py`
- Modify: `tests/test_support_diagnosis_stream.py`
- Modify: `tests/test_support_diagnosis_e2e.py`

**步骤 1：实现改动**
- 更新普通接口测试，断言 JSON 包含 `report`。
- 更新 stream 测试，断言 final event data 包含 `report`。
- 针对 timeout 样例增加 e2e/fake evidence 断言：
  - report.conclusion 不包含 `Found N diagnostic log hits`。
  - report.verified_evidence 包含日志详情。
  - report.code_candidates 包含 Graphify 候选。
  - report.verification_steps / long_term_fixes 包含 timeout 排查建议。
- 针对 Data too long 样例增加断言：
  - historical_references 包含 `DEN-26993`。
  - immediate_actions 包含缩短临床情况。
  - long_term_fixes 包含字段扩容或输入校验。

**步骤 2：补充/更新测试**
- 使用 fake/mocked runtime 或直接构造 `DiagnosisResponse`，避免依赖真实 Houyi / ES。
- 覆盖普通接口和流式接口 response shape。
- 保留旧字段断言，确保兼容。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_support_api tests.test_support_diagnosis_stream tests.test_support_diagnosis_e2e`
- Expected: 接口和端到端回归通过。

**完成标准：**
- 普通接口和流式接口都返回 report。
- 两个演示样例都有结构化、可执行报告。

### 任务 10：最终统一校验

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Test: `tests/`
- Verify: `static/index.html`

**步骤 1：执行全量单测**
- Run: `python -m unittest discover tests`
- Expected: 全量 unittest 通过。

**步骤 2：执行 readiness**
- Run: `python scripts\support_diagnosis_readiness.py`
- Expected: `status=ok` 或仅存在已知 optional gap，脚本不崩溃。

**步骤 3：接口冒烟**
- 使用 FastAPI TestClient 或本地 uvicorn 验证：
  - `GET /health` 返回 healthy。
  - `POST /api/support/diagnose` 返回 JSON，包含 `report`。
  - `POST /api/support/diagnose/stream` 返回 SSE，final data 包含 `report`。

**步骤 4：演示用例手工验证**
- 在网页端输入：
  - `今天上午 ares-api 请求门诊流水号接口 generateRegisterNo 超时，提示 timeout threshold 10 sec`
  - `今天上午 patientId:4 提交订单报错，提示 Data too long for column clinical_situation`
- Expected:
  - 页面显示完整技术支持诊断报告。
  - 不出现 `Found N diagnostic log hits`。
  - 历史参考案例有具体 root cause / temporary solution / related code。
  - timeout 和 Data too long 都有可立即处理、验证路径和长期修复建议。

**完成标准：**
- 全量测试通过。
- readiness 通过或仅记录已知 optional gap。
- 普通接口、流式接口、网页端和企微端展示结构一致。

## 执行交接

- 选项 1：当前会话后续按本计划逐条实现。
- 选项 2：由用户在新会话中基于本计划执行。

本计划不包含 commit、push、部署或 Jira 附件上传步骤。
