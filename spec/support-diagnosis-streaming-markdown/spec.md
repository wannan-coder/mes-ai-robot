# 技术支持诊断 Markdown 渲染与流式输出设计

## 用户确认内容

- 采用前端安全 Markdown 渲染，解决 LLM 输出中的 `###`、`**`、列表等 Markdown 标记原样显示问题。
- 新增后端步骤级 SSE 流式输出，让前端能实时展示诊断进度。
- 不做 LLM token 级流式输出；本次只做工具链步骤级流式。
- 保留现有 `POST /api/support/diagnose` 普通接口，新增加 `POST /api/support/diagnose/stream`。
- 前端优先使用 stream 接口，失败时 fallback 到普通接口。
- 工具失败只作为 step failed/gap 展示，不中断整体诊断；只有 runtime 级错误才发 error 事件终止。
- spec 目录使用 `spec/support-diagnosis-streaming-markdown/`。
- 当前 `static/index.html` 已存在一处误提前实现的 Markdown renderer 原型变更，后续正式实现时保留并继续完善，不先 revert。

## 流程与仓库约束

- 工作区清单来自 `C:/Users/admin/workspace/AI-mes/.workspace/Readme.md`。
- 目标仓库为 `code/mes-ai-robot`。
- 当前分支为 `feature/master/support-diagnosis-agent`。
- 已读取目标仓库 `AGENTS.md`。
- 本次设计阶段不继续修改代码。
- 当前工作区存在未提交变更：`static/index.html`，为误提前实现的 Markdown renderer 原型，已获得用户确认可作为后续实现基础。

## 背景与现状

当前前端通过 `fetch('/api/support/diagnose')` 调用后端，等待完整 `DiagnosisResponse` 返回后一次性展示：

```text
用户输入
 -> POST /api/support/diagnose
 -> 后端完整执行 Graphify / LogSearch / Houyi / LLM
 -> 返回 DiagnosisResponse
 -> 前端把 data.summary 当纯文本显示
```

因此存在两个体验问题：

1. **Markdown 原样暴露**  
   LLM summary 中的 `###`、`**`、列表等 Markdown 标记被前端作为普通文本显示。

2. **非流式等待**  
   后端要等所有诊断节点和 LLM 完成后才返回；前端只能显示“诊断中...”，用户无法知道当前正在做什么。

## 目标

P0 目标：

- LLM 返回的 Markdown summary 在前端被安全渲染为标题、加粗、列表、代码块等。
- 诊断过程能以步骤级 SSE 事件流实时展示。
- 保留普通诊断接口兼容性。
- stream 失败时能 fallback 到普通接口。
- 工具失败不导致整体诊断中断，仍能返回最终结果或明确错误事件。

## 非目标

- 不做 LLM token 级流式输出。
- 不引入复杂前端框架。
- 不引入 CDN 依赖。
- 不把诊断结果重构成完全结构化卡片系统；本次仍以 Markdown summary + 进度区为主。
- 不修改业务后端仓库。

## 推荐方案

采用：

```text
安全 Markdown 渲染
+
步骤级 SSE 流式输出
+
普通接口 fallback
```

不采用仅 Markdown 渲染方案，因为它解决不了长时间等待问题。  
不采用 LLM token 级流式方案，因为当前 Agent 的主要价值在工具链诊断，步骤级状态比逐字输出更适合演示和排障。

## 后端设计

### 新增事件模型

在 `models/support_diagnosis_models.py` 新增：

```python
class DiagnosisStreamEvent(BaseModel):
    event: Literal["started", "step", "final", "error"]
    step: str | None = None
    title: str = ""
    status: Literal["pending", "running", "done", "skipped", "failed"] = "done"
    message: str = ""
    data: dict[str, Any] = Field(default_factory=dict)
```

### 新增 stream runtime

在 `services/diagnosis_runtime_graph.py` 中保留现有：

```python
async def run(self, request: SupportDiagnosisRequest) -> DiagnosisResponse
```

新增：

```python
async def run_stream(self, request: SupportDiagnosisRequest) -> AsyncIterator[DiagnosisStreamEvent]
```

`run_stream()` 按现有节点顺序执行：

```text
case_build
memory_load
knowledge_retrieve
graphify_locate
log_search
houyi_verify
synthesize
evidence_persist
```

每个节点执行前输出：

```text
status=running
```

执行后输出：

```text
status=done / skipped / failed
```

最后输出：

```text
event=final
data=DiagnosisResponse.model_dump()
```

### 为什么不用 LangGraph 原生事件流

P0 推荐手写顺序版 `run_stream()`，原因：

- 项目已有 `_SequentialDiagnosisGraph` 兜底逻辑，顺序执行更容易复用。
- 事件格式完全受控，前端更稳定。
- 兼容 LangGraph 不可用的环境。
- 避免引入 LangGraph 内部事件格式适配复杂度。

后续可再评估 `astream_events`。

## API 设计

保留：

```text
POST /api/support/diagnose
```

新增：

```text
POST /api/support/diagnose/stream
```

返回：

```text
Content-Type: text/event-stream
```

SSE 编码格式：

```python
def encode_sse(event: DiagnosisStreamEvent) -> str:
    return f"event: {event.event}\ndata: {event.model_dump_json()}\n\n"
```

示例：

```text
event: started
data: {"event":"started","title":"开始诊断","status":"running","message":"正在初始化诊断链路","data":{}}

event: step
data: {"event":"step","step":"case_build","title":"线索抽取","status":"done","message":"识别到 service=ares-api、api=generateRegisterNo、关键词=timeout","data":{}}

event: step
data: {"event":"step","step":"log_search","title":"日志检索","status":"done","message":"日志已检索但未命中","data":{"reason_code":"log_no_hits"}}

event: final
data: {"event":"final","status":"done","message":"诊断完成","data":{"case_id":"...","summary":"..."}}
```

## 步骤定义

固定 step key：

| step | 标题 | 说明 |
| --- | --- | --- |
| `case_build` | 线索抽取 | 识别时间、trace、service、API、字段、错误关键词 |
| `memory_load` | 历史案例检索 | 查询本地诊断记忆 |
| `knowledge_retrieve` | 知识库检索 | 查询内置历史案例/知识库 |
| `graphify_locate` | 代码图谱定位 | 查询 Graphify 候选模块 |
| `log_search` | 日志检索 | 调用日志/ES CLI 检索 |
| `houyi_verify` | Houyi 数据验证 | 执行只读 Houyi 模板 |
| `synthesize` | 诊断结论生成 | 生成最终 summary |
| `evidence_persist` | 证据保存 | 保存 case/evidence |

## 状态与消息映射

### 日志

| reason_code | 前端消息 |
| --- | --- |
| `log_success` | 日志已命中 |
| `log_no_hits` | 日志已检索但未命中 |
| `log_query_failed` | 日志查询失败 |
| `log_query_too_broad` | 日志查询条件过宽，已跳过 |
| `log_profile_missing` | 日志配置或 profile 不完整 |
| `log_disabled` | 日志检索未启用 |

### Houyi

| reason_code | 前端消息 |
| --- | --- |
| `sql_success` | Houyi 已执行只读模板 |
| `sql_no_rows` | Houyi 模板查无记录 |
| `sql_template_not_applicable` | 当前线索不适用 Houyi 模板 |
| `sql_template_missing` | 未匹配到安全 SQL 模板 |
| `sql_auth_failed` | Houyi 登录态失效 |
| `sql_query_failed` | Houyi 查询失败 |
| `sql_disabled` | Houyi 未启用 |

### Graphify

| 条件 | 前端消息 |
| --- | --- |
| 存在 graph evidence | Graphify 已定位候选代码 |
| 存在 Graphify gap | Graphify 未获得候选代码 |

### 历史案例

| 条件 | 前端消息 |
| --- | --- |
| 存在 historical evidence | 已找到历史相似案例 |
| 无 historical evidence | 未找到高可信历史相似案例 |

## 异常处理

工具级失败：

- Graphify 不可用。
- LogSearch 查询失败。
- Houyi 登录失效。
- Houyi 模板不适用。
- 历史案例检索失败。

这些都应输出 `step failed/skipped/done`，并继续后续步骤。  
最终结果中依然通过 evidence gap 表达缺口。

runtime 级失败：

- 请求参数非法，无法构建 case。
- runtime 崩溃，无法形成 response。
- final 序列化失败。

这些输出：

```text
event=error
```

并终止 stream。

客户端断开：

- 后端不需要继续处理。
- 不强制写 error。

## 前端设计

### 调用策略

前端优先调用：

```javascript
fetch('/api/support/diagnose/stream', {
  method: 'POST',
  headers: {'Content-Type': 'application/json'},
  body: JSON.stringify(payload)
})
```

因为需要 POST JSON body，不使用原生 `EventSource`。  
使用 `ReadableStream.getReader()` 解析 SSE。

失败时 fallback：

```javascript
fetch('/api/support/diagnose')
```

并提示：

```text
流式诊断不可用，已切换普通诊断。
```

### 消息结构

assistant 消息内部建议：

```html
<div class="content">
  <div class="progress"></div>
  <div class="result md"></div>
</div>
<div class="meta"></div>
```

进度区展示：

```text
○ 线索抽取中
✓ 线索抽取完成
✓ 代码图谱定位完成
! 日志已检索但未命中
- Houyi 数据验证跳过：当前线索不适用模板
✓ 诊断结论生成完成
```

状态图标：

| status | 图标 |
| --- | --- |
| `running` | `○` |
| `done` | `✓` |
| `skipped` | `-` |
| `failed` | `!` |

### Markdown 渲染

前端内置轻量 Markdown renderer：

支持：

- `#` / `##` / `###` 标题。
- `**加粗**`。
- `` `行内代码` ``。
- 代码块。
- `- item` 无序列表。
- `1. item` 有序列表。
- 普通换行段落。

安全策略：

- 所有文本先 HTML escape。
- 不支持原生 HTML。
- 不从 CDN 加载第三方库。
- 用户输入仍然用 `textContent`。
- renderer 异常时 fallback 到纯文本展示。

## 测试策略

### 后端测试

新增或更新：

- `tests/test_support_api.py`
- `tests/test_diagnosis_runtime_graph.py`
- 可新增 `tests/test_support_diagnosis_stream.py`

测试点：

1. `/api/support/diagnose/stream` 返回 `text/event-stream`。
2. 正常请求包含 `started`、多个 `step`、一个 `final`。
3. `log_no_hits` 不终止 stream。
4. `sql_template_not_applicable` 不终止 stream。
5. runtime 异常返回 `error` event。
6. 原 `/api/support/diagnose` 行为不变。

### 前端验证

手工或轻量 DOM 验证：

1. `### 标题` 渲染为标题。
2. `**加粗**` 渲染为 strong。
3. `- item` 渲染为列表。
4. `<script>` 被 escape，不执行。
5. stream 事件逐步更新进度区。
6. stream 失败 fallback 普通接口。

## 验收标准

后端：

- `POST /api/support/diagnose` 兼容旧行为。
- `POST /api/support/diagnose/stream` 可用。
- 正常请求输出 started/step/final。
- 工具 gap 不终止 stream。
- runtime 错误输出 error。
- 全量 `python -m unittest discover tests` 通过。

前端：

- LLM Markdown 不再原样显示 `###`、`**`。
- 诊断过程中能看到步骤状态更新。
- final 后展示 Markdown 渲染后的结果。
- stream 失败能 fallback 普通诊断。
- HTML/script 不会执行。

## 演示用例

输入：

```text
今天上午 ares-api 请求门诊流水号接口 generateRegisterNo 超时，提示 timeout threshold 10 sec
```

预期进度：

```text
○ 线索抽取中
✓ 线索抽取完成
✓ 历史案例检索完成
✓ 代码图谱定位完成
! 日志已检索但未命中
- Houyi 数据验证跳过：当前线索不适用模板
✓ 诊断结论生成完成
```

预期结果：

- Markdown 标题、加粗、列表正常渲染。
- 下方仍能看到 evidence status 和 next actions。

## 后续实现建议

1. 将当前 `static/index.html` Markdown renderer 原型纳入正式实现，补足 stream UI。
2. 新增 `DiagnosisStreamEvent`。
3. 新增 `DiagnosisRuntimeGraph.run_stream()`。
4. 新增 `/api/support/diagnose/stream`。
5. 增加后端 stream 单元测试。
6. 做前端手工验证和 `/diagnose` fallback 验证。
