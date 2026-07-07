# 技术支持诊断 Markdown 渲染与流式输出实施计划

**Jira:** 无，本地任务 `support-diagnosis-streaming-markdown`

**目标：** 让技术支持诊断前端安全渲染 LLM Markdown 输出，并通过步骤级 SSE 流式接口实时展示诊断进度，提升演示和排障体验。

**范围边界：** 仅修改 `mes-ai-robot`。保留现有 `/api/support/diagnose` 普通接口；新增 `/api/support/diagnose/stream`。前端优先使用 stream，失败 fallback 普通接口。不做 LLM token 级流式，不引入 CDN 或前端框架，不修改业务后端仓库。

**仓库与分支基线：**
- `mes-ai-robot`: `feature/master/support-diagnosis-agent`（用户指定；本任务无 Jira/fixVersion，未切换到 `origin/rc-dev/*`）

**技术路径：** 先补充 stream 事件模型和 runtime 顺序流式执行能力，再在 FastAPI support router 暴露 SSE 接口。随后完善 `static/index.html` 中已存在的 Markdown renderer 原型，增加 stream 解析、进度区和 fallback。最后补充后端单测与前端手工验证步骤，统一跑全量 unittest。

---

## 前置记录

- 已读取 `C:/Users/admin/workspace/AI-mes/.workspace/Readme.md`。
- 已读取 `C:/Users/admin/workspace/AI-mes/code/mes-ai-robot/AGENTS.md`。
- 已读取 `C:/Users/admin/workspace/AI-mes/code/mes-ai-robot/spec/support-diagnosis-streaming-markdown/spec.md`。
- 当前工作区存在未提交变更：
  - `static/index.html`：Markdown renderer 原型，用户确认保留并继续完善。
  - `spec/support-diagnosis-streaming-markdown/spec.md`：本次设计文档。
- 本任务不执行 stash，不切换分支；该偏差已在 spec 中记录。

---

### 任务 1：新增诊断流事件模型

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `models/support_diagnosis_models.py`
- Test: `tests/test_support_diagnosis_models.py`

**步骤 1：实现改动**
- 新增 `DiagnosisStreamEvent` Pydantic 模型。
- 字段包含 `event`、`step`、`title`、`status`、`message`、`data`。
- `event` 限定为 `started/step/final/error`。
- `status` 限定为 `pending/running/done/skipped/failed`。
- 确保 `data` 默认空 dict，便于 SSE 序列化。

**步骤 2：补充/更新测试**
- 新增测试：默认创建 step event 时 `data={}`。
- 新增测试：`final` event 可携带 `DiagnosisResponse.model_dump()`。
- 新增测试：非法 event/status 被 Pydantic 拒绝。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_support_diagnosis_models`
- Expected: 模型测试通过。

**完成标准：**
- stream event 模型可序列化为 JSON。
- 旧 `DiagnosisResponse` 和现有模型测试不受影响。

---

### 任务 2：实现 DiagnosisRuntimeGraph.run_stream

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `services/diagnosis_runtime_graph.py`
- Test: `tests/test_diagnosis_runtime_graph.py`

**步骤 1：实现改动**
- 在 `DiagnosisRuntimeGraph` 中新增 `async def run_stream(self, request)`。
- 按现有顺序执行节点：
  - `_case_build`
  - `_memory_load`
  - `_knowledge_retrieve`
  - `_graphify_locate`
  - `_log_search`
  - `_houyi_verify`
  - `_synthesize`
  - `_evidence_persist`
- 每个节点执行前 yield `DiagnosisStreamEvent(event="step", status="running")`。
- 每个节点执行后根据 state/evidence yield `done/skipped/failed`。
- 如果 case_build 后进入 need_more_info，则直接 synthesize 并 final。
- 最后 yield `DiagnosisStreamEvent(event="final", data=response.model_dump())`。
- runtime 级异常 yield `event="error"`，包含错误 message。

**步骤 2：补充/更新测试**
- 正常诊断流包含 `started`、多个 `step`、`final`。
- `log_no_hits` evidence 不终止 stream。
- `sql_template_not_applicable` evidence 不终止 stream。
- sparse message 进入 need_more_info 时仍有 final。
- 注入异常节点时返回 `error` event。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_diagnosis_runtime_graph`
- Expected: runtime graph 测试通过。

**完成标准：**
- `run()` 旧行为不变。
- `run_stream()` 可稳定输出步骤级事件。
- 工具 gap 不会中断最终 final。

---

### 任务 3：新增 support diagnosis SSE API

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `api/support.py`
- Test: `tests/test_support_api.py`
- Create: `tests/test_support_diagnosis_stream.py`

**步骤 1：实现改动**
- 在 `api/support.py` 引入 `StreamingResponse`。
- 新增 `POST /api/support/diagnose/stream`。
- 使用 `DiagnosisRuntimeGraph().run_stream(request)` 生成 SSE。
- 实现 `encode_sse(event)`，输出格式：
  - `event: <event>`
  - `data: <json>`
  - 空行结尾。
- 设置 `media_type="text/event-stream"`。
- 保留 `/api/support/diagnose` 不变。

**步骤 2：补充/更新测试**
- TestClient 请求 `/api/support/diagnose/stream` 返回 200。
- 响应 `content-type` 包含 `text/event-stream`。
- 响应文本包含 `event: started`、`event: step`、`event: final`。
- 模拟 runtime 异常时返回 `event: error`。
- 普通 `/api/support/diagnose` 既有测试仍通过。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_support_api tests.test_support_diagnosis_stream`
- Expected: support API 和 stream API 测试通过。

**完成标准：**
- 新 stream API 可通过 POST JSON 使用。
- SSE 格式可被前端 fetch stream 解析。
- 普通 diagnose API 保持兼容。

---

### 任务 4：完善前端 Markdown renderer 原型

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `static/index.html`

**步骤 1：实现改动**
- 保留当前已存在的 `Markdown` 轻量 renderer 原型。
- 确认 renderer 先 HTML escape，再处理有限 Markdown。
- 支持标题、加粗、行内代码、代码块、有序/无序列表、段落。
- 用户输入和错误信息继续使用 `textContent`。
- renderer 异常时 fallback 到纯文本展示。

**步骤 2：补充/更新验证**
- 手工用浏览器 console 或页面输入验证：
  - `### 标题` 渲染为标题。
  - `**加粗**` 渲染为 strong。
  - `- item` 渲染为列表。
  - `<script>alert(1)</script>` 作为文本显示，不执行。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_support_api`
- Expected: 静态挂载和 support API 相关测试仍通过。

**完成标准：**
- LLM Markdown 不再以 `###`、`**` 原样暴露。
- 未引入外部 CDN 或第三方前端依赖。

---

### 任务 5：前端接入 stream 与进度区

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `static/index.html`

**步骤 1：实现改动**
- 新增 `API.diagnoseStream(message, handlers)`。
- 使用 `fetch('/api/support/diagnose/stream', { method: 'POST', body })`。
- 用 `response.body.getReader()` 解析 SSE 文本块。
- 支持 `started`、`step`、`final`、`error` 事件。
- assistant 消息中增加：
  - `.progress` 进度区。
  - `.result.md` 结果区。
- step 事件更新进度区，running/done/skipped/failed 使用不同图标。
- final 事件渲染 Markdown 结果和 meta。

**步骤 2：补充/更新验证**
- 手工输入：
  - `今天上午 ares-api 请求门诊流水号接口 generateRegisterNo 超时，提示 timeout threshold 10 sec`
- 预期看到步骤逐步更新：
  - 线索抽取。
  - 历史案例检索。
  - 代码图谱定位。
  - 日志检索。
  - Houyi 数据验证。
  - 诊断结论生成。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_support_api tests.test_support_diagnosis_stream`
- Expected: 后端接口测试仍通过；前端静态页面可访问。

**完成标准：**
- 前端优先使用 stream。
- 用户能看到诊断步骤状态。
- final 后显示 Markdown 渲染后的结果。

---

### 任务 6：前端 fallback 到普通诊断

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Modify: `static/index.html`

**步骤 1：实现改动**
- 当 stream 请求失败、非 200、浏览器不支持 `ReadableStream` 或 SSE 解析失败时，fallback 到 `API.diagnose(message)`。
- 在进度区展示：
  - `流式诊断不可用，已切换普通诊断。`
- fallback 完成后仍用 Markdown renderer 渲染普通诊断结果。
- 确保按钮 disabled 状态在成功、失败、fallback 后都能恢复。

**步骤 2：补充/更新验证**
- 临时将 stream URL 改错或 mock 后端 404，验证 fallback 生效。
- 普通 `/api/support/diagnose` 返回后页面仍展示 Markdown 渲染结果。

**步骤 3：本任务局部验证（不做全量 build）**
- Run: `python -m unittest tests.test_support_api`
- Expected: support API 测试通过。

**完成标准：**
- stream 不可用时页面不会卡死。
- fallback 路径和原普通诊断体验兼容。

---

### 任务 7：最终统一校验与演示验证

**仓库：** `mes-ai-robot`

**分支基线：** `feature/master/support-diagnosis-agent`

**文件：**
- Test: `tests/`
- Verify: `static/index.html`
- Verify: `scripts/support_diagnosis_readiness.py`

**步骤 1：执行全量单测**
- Run: `python -m unittest discover tests`
- Expected: 全量 unittest 通过。

**步骤 2：执行 readiness**
- Run: `python scripts\support_diagnosis_readiness.py`
- Expected: 输出 `status=ok` 或明确 optional gap；脚本不崩溃。

**步骤 3：服务与接口冒烟**
- Run: `python -m uvicorn api.main:app --host 127.0.0.1 --port 8000`
- Verify:
  - `GET /health` 返回 healthy。
  - `POST /api/support/diagnose` 返回普通 JSON。
  - `POST /api/support/diagnose/stream` 返回 SSE 文本，包含 final。

**步骤 4：前端演示验证**
- 打开 `http://127.0.0.1:8000/`。
- 输入：
  - `今天上午 ares-api 请求门诊流水号接口 generateRegisterNo 超时，提示 timeout threshold 10 sec`
- Expected:
  - 页面逐步显示诊断步骤。
  - 最终报告 Markdown 正常渲染。
  - 证据状态和下一步建议仍显示。

**完成标准：**
- 全量测试通过。
- stream API 可用。
- 前端 Markdown 与进度区演示效果符合 spec。
- fallback 路径经手工验证。

---

## 执行交接

- 选项 1：当前会话后续按任务逐条实现。
- 选项 2：在新会话中基于本 plan 执行。

本计划不包含 commit 步骤，不自动触发执行类 skill，不执行 Jira 附件上传。
