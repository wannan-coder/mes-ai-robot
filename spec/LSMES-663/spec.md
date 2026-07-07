# LSMES-663 技术支持 Agent 诊断可信度硬化设计

## 用户确认内容

- Jira 号：`LSMES-663`。
- 工作区清单来自 `C:/Users/admin/workspace/AI-mes/.workspace/Readme.md`。
- 目标仓库为 `code/mes-ai-robot`，仓库用途为技术支持 agent。
- 用户确认只读分析基线使用当前分支 `feature/master/support-diagnosis-agent`。
- 当前分析基线 HEAD：`c09439e4ff83a2510e116bf26d9802eb9a5d19f9`。
- `mes-ai-robot` 工作区干净，已读取仓库 `AGENTS.md`。
- workspace 根目录与仓库上级目录未发现全局 / group `AGENTS.md`，按流程记录为约束缺口；用户已确认继续基于当前 feature 分支分析。
- 设计方案已确认：采用后端证据等级硬化与输出约束。
- 用户特别确认：前端 Houyi 和日志默认开启行为不改，不新增前端开关，不关闭默认工具调用。

## 背景

用户在测试技术支持诊断 agent 时输入：

```text
今天上午 patientId:4 提交订单报错，提示 Data too long for column clinical_situation
```

页面返回的诊断链路显示：

- 线索抽取成功：`patient_id=4`、`field=clinical_situation`、`error_type=Data too long`。
- 历史案例检索命中多条相似案例。
- Graphify 返回 20 个候选模块。
- 日志检索完成但未命中。
- Houyi 数据验证失败，原因是登录态失效。
- 最终输出仍给出了较强的“字段容量不足”根因倾向。

用户反馈的问题不是业务字段本身，而是 agent 项目的诊断能力还不够可靠：工具失败、历史案例、Graphify 候选和真实证据之间的边界不够清楚，导致用户读起来像已经完成了线上确认。

## 当前实现分析

### 入口与运行时

相关文件：

- `api/support.py`
- `agents/support_diagnosis.py`
- `services/diagnosis_runtime.py`
- `services/diagnosis_runtime_graph.py`

当前 `/api/support/diagnose/stream` 直接使用 `DiagnosisRuntimeGraph`，按以下节点流转：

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

普通 `/api/support/diagnose` 通过 `SupportDiagnosisAgent -> DiagnosisRuntime -> DiagnosisRuntimeGraph` 间接进入同一图运行时。

### 前端默认行为

`static/index.html` 的请求 payload 当前固定设置：

```javascript
allow_sql: true,
allow_log_search: true
```

本任务不修改该行为。Houyi 和日志仍默认开启，因此后端必须在默认执行外部工具的情况下，把工具失败、未命中和证据缺口表达清楚。

### 工具自动启用行为

`services/diagnosis_runtime_graph.py` 中 `_effective_allow()` 会读取：

- `HOUYI_AUTO_ENABLED`
- `LOG_SEARCH_AUTO_ENABLED`

`api/support.py` health 输出也按环境变量展示自动启用状态。当前本地健康检查显示 Houyi CLI、ES CLI、Graphify、LLM 均 configured，且 Houyi / 日志 auto enabled 为 true。

因此本问题不是“是否允许调用工具”，而是工具调用失败或无命中后，最终诊断是否仍被包装成已确认。

### 证据分类与总结

相关文件：

- `services/evidence_bundle.py`
- `services/diagnosis_synthesizer.py`
- `services/llm_summarizer.py`
- `services/prompts/final_summary_prompt.py`

当前已有 `EvidenceBundle`，可区分：

- `verified_evidence`
- `historical_evidence`
- `gaps`
- `guardrails`

但 `DiagnosisSynthesizer._summary()` 仍会优先取历史案例摘要，尤其是非 `DiagnosisMemory` 的 `historical_case`。这会让历史相似模式在没有当前日志 / SQL 直接证据时，看起来像当前结论。

### Graphify 证据语义

相关文件：

- `tools/graphrag_locator.py`
- `tools/graphify_tool.py`
- `tools/graphify_client.py`

当前 Graphify 逻辑按关键词搜索节点，并返回最多 20 个候选模块：

```text
Graphify located N candidate modules
```

这只能说明代码候选路径，不能说明当前线上请求已经命中这些代码，更不能单独确认根因。

### Houyi 失败语义

相关文件：

- `tools/houyi_cli_adapter.py`
- `tools/houyi_query_templates.py`
- `tools/houyi_tool.py`

当前已支持：

- 只读 SQL 模板。
- `visit_field_length_by_patient_id` 等字段长度模板。
- 认证失败映射为 `sql_auth_failed`。

但最终输出层仍需要把 `sql_auth_failed` 作为证据缺口处理，不能把数据库验证描述为已完成。

### 日志未命中语义

相关文件：

- `tools/log_search.py`
- `services/log_search_plan.py`
- `tools/elasticsearch_cli_adapter.py`

当前 `log_no_hits` 只表示查询成功但当前条件未命中。最终回复不得表达为“线上没有该问题”或“日志证明没有异常”。

## 核心问题

1. 证据等级缺失
   当前 response 只有 `confidence`，不足以表达“已验证 / 倾向 / 证据不足”的诊断等级。

2. 历史案例容易被写成当前事实
   历史案例是模式参考，不是当前 `patientId=4` 的事实证据。

3. Graphify 候选边界不够硬
   Graphify 当前返回候选代码模块，但输出文案容易让用户理解为已完成代码根因定位。

4. 工具失败后仍可能形成强结论
   Houyi `sql_auth_failed`、日志 `log_no_hits` 是缺口，不应推高结论确定性。

5. Prompt guardrail 不足以兜底
   仅靠最终 LLM prompt 约束不稳定，必须在后端数据结构和 summary 生成前先完成证据等级判定。

## 目标

- 在不关闭前端默认 Houyi / 日志调用的前提下，让后端清晰区分已验证证据、历史参考、代码候选和证据缺口。
- 新增或等价实现诊断等级字段，表达 `verified / probable / insufficient`。
- 没有 SQL 或日志直接证据时，禁止输出“已确认根因”。
- Houyi 登录失败时，明确提示需要恢复登录态后才能做数据库验证。
- 日志未命中时，明确提示“当前查询条件未命中”，并给出补充 traceId/requestId/时间/服务名的建议。
- Graphify 只作为代码候选路径，不单独确认根因。
- 保持现有 API 和流式接口兼容，允许新增字段但不破坏现有字段。

## 非目标

- 不修改 `ls-wb`、`dentalx-backend` 等业务仓库。
- 不关闭前端默认 `allow_sql=true` / `allow_log_search=true`。
- 不新增前端工具授权开关。
- 不允许 LLM 自由生成 SQL。
- 不允许 LLM 自由生成 ES DSL。
- 不在本任务中实现复杂多轮自动追查闭环。
- 不把 Graphify 候选模块直接当作当前线上根因。

## 推荐方案

采用“后端证据等级硬化 + 最终表达约束”方案。

### 方案取舍

#### 方案 A：后端证据等级硬化，推荐

实现路径：

- 在后端根据 EvidenceBundle 计算诊断等级。
- 调整 synthesizer 和 LLM compact input，让最终摘要必须服从证据等级。
- 保留前端默认开启 Houyi / 日志。
- 补充测试覆盖工具失败、无命中、Graphify-only、historical-only 等场景。

优点：

- 直接解决当前截图暴露的问题。
- 不依赖 prompt 单点约束。
- 不影响用户当前测试方式。
- 改动集中在 `mes-ai-robot` 后端。

风险：

- 如果新增 response 字段，需要确保前端和旧调用方兼容。
- 需要更新测试断言，避免只看 `confidence`。

#### 方案 B：只改 Prompt 和文案

实现路径：

- 加强 `FINAL_SUMMARY_PROMPT`。
- 修改少量 UI 文案。

优点：

- 成本低。

风险：

- LLM 仍可能越权表达。
- 后续同类问题会反复出现。

#### 方案 C：完整多轮诊断 Agent

实现路径：

- 自动检测 Houyi 登录。
- 自动追问缺失字段。
- 自动二阶段日志 / SQL 查询。

优点：

- 体验最好。

风险：

- 范围较大，不适合作为 LSMES-663 第一阶段。

## 设计方案

### 架构边界

本任务只修改 `mes-ai-robot`。

重点模块：

- `services/diagnosis_runtime_graph.py`
- `services/diagnosis_synthesizer.py`
- `services/evidence_bundle.py`
- `services/llm_summarizer.py`
- `services/prompts/final_summary_prompt.py`
- `models/support_diagnosis_models.py`
- `tests/`

不修改业务后端仓库，不修改前端默认开启 Houyi / 日志的行为。

### 诊断等级

建议新增字段：

```python
DiagnosisLevel = Literal["verified", "probable", "insufficient"]
```

可放在 `DiagnosisResponse`：

```python
class DiagnosisResponse(BaseModel):
    case_id: str
    summary: str
    confidence: Confidence = "low"
    diagnosis_level: DiagnosisLevel = "insufficient"
    evidence_grade: str = ""
    stage: str = "diagnosed"
    evidence: list[Evidence] = Field(default_factory=list)
    missing_slots: list[str] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)
    deep_report_paths: list[str] = Field(default_factory=list)
```

如需降低兼容风险，也可以先不扩展模型字段，而是在 `summary` 和 evidence content 中体现等级。但推荐显式字段，便于前端、测试和后续自动化消费。

### 等级判定规则

#### verified

满足任一：

- 有 `log` evidence 且 reason_code 为 `log_success`，同时有 Graphify 或 SQL 支撑。
- 有 `sql` evidence 且 reason_code 为 `sql_success`，并且结果直接验证了当前业务锚点和目标字段 / 状态。
- 有日志命中明确错误栈，并且 Graphify 定位到对应候选路径。

表达约束：

- 可以使用“已验证证据显示”。
- 可以给出较明确的根因判断。

#### probable

满足任一：

- 有历史案例 + Graphify 候选，但没有当前 SQL/log 直接证据。
- 有 Graphify 候选 + 用户输入中的明确错误字段 / 错误文本。
- 有历史案例 + 当前线索高度匹配，但工具验证失败或未命中。

表达约束：

- 只能使用“根因倾向”“初步判断”“历史相似模式提示”。
- 禁止使用“已确认根因”。

#### insufficient

满足任一：

- 只有 gap，没有真实 evidence。
- 只有日志未命中 / Houyi 失败 / Graphify 无候选。
- 缺少关键业务锚点、时间窗口或完整错误文本。

表达约束：

- 输出应以补充信息和恢复工具为主。
- 不输出具体根因，只输出待验证方向。

### EvidenceBundle 扩展

建议在 `EvidenceBundle` 中增加：

```python
diagnosis_level: Literal["verified", "probable", "insufficient"]
evidence_grade_reasons: list[str]
```

示例：

```json
{
  "diagnosis_level": "probable",
  "evidence_grade_reasons": [
    "historical_case_matched",
    "graph_candidates_found",
    "log_no_hits",
    "sql_auth_failed"
  ]
}
```

这样最终 LLM 不需要自行判断证据等级，只能按后端已判定等级组织话术。

### Synthesizer 调整

`DiagnosisSynthesizer._summary()` 不应继续优先返回历史案例 summary。

推荐逻辑：

1. 先计算 evidence grade。
2. `verified` 时优先取 log/sql 直接证据摘要。
3. `probable` 时生成“根因倾向”摘要，并明确缺少当前验证。
4. `insufficient` 时生成“诊断线索不足 / 工具验证未完成”摘要。

历史案例只能进入“历史参考”，不能作为主摘要的事实陈述。

### LLM Prompt 调整

`FINAL_SUMMARY_PROMPT` 增加诊断等级硬规则：

```text
你必须服从 EvidenceBundle.diagnosis_level。

当 diagnosis_level=verified：
- 可以表达“已验证证据显示”。

当 diagnosis_level=probable：
- 只能表达“根因倾向 / 初步判断 / 历史相似模式提示”。
- 禁止表达“已确认根因”。

当 diagnosis_level=insufficient：
- 不得输出具体根因结论。
- 应输出需要补充的信息、工具恢复动作和下一步验证路径。
```

保留现有规则：

- `historical_evidence` 不代表当前对象。
- `gaps` 不能作为事实。
- 没有 log evidence 不得声称日志已验证。
- 没有 sql evidence 不得声称数据库已验证。
- Graphify 只是代码候选路径。

### Houyi 处理

保持默认调用 Houyi。

当出现 `sql_auth_failed`：

- evidence type 必须为 `gap`。
- diagnosis_level 不得因 Houyi evidence 提升。
- summary 必须明确：
  - Houyi 登录态失效。
  - 当前无法验证数据库字段长度 / 业务数据。
  - 需要重新登录 Houyi CLI 后再执行只读模板。

建议 next_actions 包含：

```text
重新登录 Houyi CLI 后再执行只读模板验证
```

### 日志处理

保持默认调用日志。

当出现 `log_no_hits`：

- evidence type 必须为 `gap`。
- 语义为当前查询条件未命中。
- 不得表达为线上没有问题。
- next_actions 应建议补充更准确时间、traceId、requestId 或服务名。

当出现 `log_query_failed`：

- 不得表达为未命中。
- 应提示检查 ES CLI、profile 或查询配置。

### Graphify 处理

Graphify 返回模块时：

- 仍可作为 `graph` evidence。
- 但 content 或 summary 应体现 `candidate` 语义。
- 没有 log/sql 直接证据时，Graphify 只能支持 `probable`，不能支持 `verified`。

建议 summary 从：

```text
Graphify located 20 candidate modules
```

进一步转为中文最终表达：

```text
代码图谱找到候选路径，但尚未被当前日志或数据库证据验证。
```

### API 兼容

现有字段保持：

- `case_id`
- `summary`
- `confidence`
- `stage`
- `evidence`
- `missing_slots`
- `next_actions`
- `deep_report_paths`

允许新增：

- `diagnosis_level`
- `evidence_grade`

若前端未使用新增字段，不影响现有展示。

### 流式事件

`DiagnosisStreamEvent` 可保持不变。

但 `synthesize` final data 中应包含新增诊断等级字段。前端当前 `render(data)` 会忽略未知字段，因此兼容。

后续可选择在 evidenceStatus 中展示 diagnosis_level，但本任务不要求前端改造。

## 异常语义表

### Houyi

| reason_code | 分类 | 最终表达 |
| --- | --- | --- |
| `sql_success` | verified evidence | Houyi 只读模板已验证数据 |
| `sql_no_rows` | gap | 模板查无记录，不能证明无问题 |
| `sql_auth_failed` | gap | Houyi 登录态失效，数据库验证未完成 |
| `sql_query_failed` | gap | Houyi 查询失败 |
| `sql_template_missing` | gap | 未匹配安全 SQL 模板 |
| `sql_template_not_applicable` | gap | 当前线索不适用 Houyi 模板 |
| `sql_disabled` | gap | SQL 未启用；本任务中前端默认开启，但保留兼容 |

### LogSearch

| reason_code | 分类 | 最终表达 |
| --- | --- | --- |
| `log_success` | verified evidence | 日志已命中 |
| `log_no_hits` | gap | 当前查询条件未命中 |
| `log_query_failed` | gap | 日志查询失败 |
| `log_query_too_broad` | gap | 查询条件过宽，已跳过 |
| `log_profile_missing` | gap | 日志 profile 缺失或不完整 |
| `log_disabled` | gap | 日志未启用；本任务中前端默认开启，但保留兼容 |

### Graphify

| 情况 | 分类 | 最终表达 |
| --- | --- | --- |
| 找到候选模块 | graph evidence | 代码候选路径 |
| 没有候选 | gap | 代码图谱未找到候选 |
| 图谱缺失 / 查询失败 | gap | Graphify 不可用或查询失败 |

### Historical

| 情况 | 分类 | 最终表达 |
| --- | --- | --- |
| 高相似历史案例 | historical_evidence | 历史相似模式，仅供参考 |
| 只有历史案例 | probable 或 insufficient | 不得确认当前根因 |

## 示例输出约束

针对本次测试输入，如果日志未命中且 Houyi 登录失败，推荐表达：

```text
根因倾向 / 初步判断：
当前问题与历史 Data too long / clinical_situation 字段容量不足模式高度相似，代码图谱也找到相关候选路径。但当前日志查询未命中，Houyi 登录态失效，尚未完成当前 patientId:4 的数据库和日志验证。因此只能作为根因倾向，不能视为已确认根因。

证据缺口：
- 日志：当前查询条件未命中，需要补充更准确时间、traceId/requestId 或服务名后重查。
- Houyi：登录态失效，无法验证 ace_patients_visit.clinical_situation 的当前字段长度和输入长度。

下一步建议：
1. 重新登录 Houyi CLI 后执行字段长度只读模板。
2. 补充 traceId/requestId 或更准确时间窗口后重新检索日志。
```

禁止表达：

```text
数据库中 clinical_situation 字段容量不足导致保存失败。
```

除非已有当前 SQL 或日志直接证据。

## 测试策略

### 单元测试

#### DiagnosisSynthesizer

- `historical_case` only -> `diagnosis_level=probable` 或 `insufficient`，summary 使用“倾向/历史参考”。
- `graph + historical + log_no_hits + sql_auth_failed` -> `probable`，不能使用“已确认”。
- `log_success + graph` -> `verified`。
- `sql_success` 且模板验证当前业务锚点 -> `verified`。
- only gaps -> `insufficient`。

#### EvidenceBundleBuilder

- graph/log/sql 进入 verified evidence，但 Graphify 要保留 candidate 语义。
- historical_case 进入 historical_evidence。
- gap reason_code 完整进入 gaps。
- bundle 输出包含 diagnosis_level 和 grade reasons。

#### LLM Summarizer

- compact input 包含 `diagnosis_level`。
- `probable` 输入时 prompt 中必须禁止“已确认根因”。
- `sql_auth_failed` 不被表达成数据库验证完成。
- `log_no_hits` 不被表达成线上无问题。

#### Runtime Graph

- 用户输入 `今天上午 patientId:4 提交订单报错，提示 Data too long for column clinical_situation`，mock 日志 `log_no_hits`、Houyi `sql_auth_failed`，期望：
  - response 不为 high verified。
  - response summary 不包含“已确认根因”。
  - next_actions 包含重新登录 Houyi 和补充日志线索。

#### Graphify

- Graphify-only 不得产生 `verified`。
- Graphify 候选 summary 或 content 中体现 candidate。

### 接口 / 流式测试

- `/api/support/diagnose` 返回新增字段且兼容旧字段。
- `/api/support/diagnose/stream` final event data 包含新增字段。
- 前端默认 `allow_sql=true`、`allow_log_search=true` 不变。
- 流式过程中 `sql_auth_failed`、`log_no_hits` 不终止 final 输出。

## 验收标准

- AC1：前端仍默认开启 Houyi 和日志，不新增前端开关。
- AC2：Houyi `sql_auth_failed` 时，最终输出明确为数据库验证未完成。
- AC3：日志 `log_no_hits` 时，最终输出明确为当前查询条件未命中，不表达为线上无问题。
- AC4：只有历史案例和 Graphify 候选时，最终输出为根因倾向，不表达为已确认根因。
- AC5：Graphify 候选不单独把诊断等级提升到 verified。
- AC6：有 SQL 或日志直接证据时，才允许输出 verified 级别诊断。
- AC7：普通接口和流式接口行为一致。
- AC8：新增 / 调整的 unittest 通过，最终 `python -m unittest discover tests` 通过。

## 实施建议

建议按以下顺序实现：

1. 在模型或内部对象中增加 diagnosis level / evidence grade。
2. 在 EvidenceBundleBuilder 中计算等级和原因。
3. 调整 DiagnosisSynthesizer，不再优先用历史案例 summary 作为事实摘要。
4. 调整 LLM compact input 与 `FINAL_SUMMARY_PROMPT`。
5. 调整 Houyi / LogSearch gap 在 next_actions 中的表达。
6. 补齐单元测试和流式接口回归测试。

## 风险与兼容

- 新增 response 字段应使用默认值，避免旧调用方反序列化失败。
- LLM 仍可能越权表达，因此后端 fallback summary 必须已经满足等级约束。
- 前端默认开启工具会继续暴露登录态 / profile 问题，因此 health 和最终输出必须把工具状态讲清楚。
- 当前 workspace / group 缺少 AGENTS.md，已记录为流程缺口；本设计基于用户确认的 feature 分支继续推进。

---

# LSMES-663 追加设计：技术支持诊断报告增强

## 用户追加确认内容

- 用户在网页端和企微端复测后确认：当前输出仍“不够像技术支持”，主要缺少具体解决方案、历史相似案例详情和日志命中详情。
- 用户确认采用方案 A：后端新增统一 `DiagnosisReport` 展示层，网页端和企微端都基于同一个 report 渲染。
- 用户确认架构边界：
  - `EvidenceBundleBuilder` 继续负责证据分类和等级。
  - `DiagnosisSynthesizer` 继续负责 `summary / confidence / diagnosis_level / next_actions`。
  - 新增 `DiagnosisReportBuilder` 负责面向用户的技术支持报告结构。
  - 网页端和企微端优先渲染 `DiagnosisResponse.report`，无 report 时 fallback 旧逻辑。
- 用户确认接口字段与展示结构：
  - `DiagnosisResponse` 新增可选 `report` 字段。
  - report 展示 `诊断结论 / 判断状态 / 已验证证据 / 历史参考案例 / 候选代码路径 / 可立即处理 / 根因验证路径 / 长期修复建议 / 证据缺口 / 需要补充的信息`。
- 用户确认兜底策略：
  - report 构建不依赖 LLM 成功。
  - LLM 失败、工具失败、日志未命中、Houyi 不适用等场景都必须生成可读报告。
  - report 构建失败时 fallback 到旧 `summary + next_actions`。

## 追加背景

在已完成诊断可信度硬化、流式输出和 Markdown 渲染后，用户继续在网页端和企微端验证技术支持 agent。

典型输入：

```text
今天上午 ares-api 请求门诊流水号接口 generateRegisterNo 超时，提示 timeout threshold 10 sec
```

当前网页端输出示例暴露的问题：

```text
已验证证据显示：Found 4 diagnostic log hits

证据状态：
- Graphify 已定位候选代码
- 日志已命中
- Houyi 模板不适用当前线索

下一步建议：
1. 补充或确认 patientId、orderId、visitId、患者姓名、门诊流水号等业务锚点后再进行 Houyi 数据验证
```

当前企微端输出虽然展示了诊断过程和部分 evidence，但仍存在：

- 诊断结论中出现内部摘要 `Found 4 diagnostic log hits`。
- 相似案例只显示数量，没有展示可复用的历史根因、临时处理和相关代码。
- “下一步建议”偏验证动作，不像技术支持可直接执行的解决方案。
- 网页端和企微端分别拼装展示，输出丰富度不一致。

这说明 LSMES-663 前一阶段解决了“不能把 gap / historical / graph 写成已确认根因”的可信度问题，但尚未解决“可信之后如何更有用、更像技术支持报告”的产品体验问题。

## 当前实现补充分析

### 网页端展示

相关文件：

- `static/index.html`

当前网页端 `render(data)` 主要拼接：

- `data.summary`
- `evidenceStatus(data.evidence)`
- `data.next_actions`

它没有展开：

- `log` evidence 的 `hits` / `attempts`
- `historical_case` evidence 的原始案例字段
- `graph` evidence 的候选模块 detail
- `sql` evidence 的观测值和 guardrail

因此即便后端 evidence 里已有较多信息，网页端仍显示得比较薄。

### 企微端展示

相关文件：

- `services/wechat_output_formatter.py`

企微端已经有较多 formatter 逻辑，例如：

- `_log_evidence_detail()`
- `_graph_evidence_detail()`
- `_next_action_lines()`

但仍存在两个问题：

1. formatter 是企微私有逻辑，网页端复用不到。
2. 历史案例只统计数量，不展示案例详情。

### 历史案例结构

相关文件：

- `services/historical_case_service.py`
- `data/historical_cases/den_26993.json`

历史案例 JSON 已包含可用于技术支持输出的字段：

```json
{
  "case_key": "DEN-26993",
  "title": "医生提交重启订单报错",
  "symptom": "医生提交阶段/重启订单时页面返回 Error updating database",
  "root_cause": "baseInfo.clinicalSituation 超过 ace_patients_visit.clinical_situation 字段容量导致保存失败",
  "temporary_solution": "缩短阶段临床情况后重新提交",
  "related_tables": ["ace_patients_visit"],
  "related_fields": ["clinical_situation", "clinicalSituation"],
  "related_code": [
    "VisitOrderController.addVisitBraceOrder",
    "VisitOrderFacadeService.saveVisitBraceOrder",
    "AcePatientsVisitMapper.updateByPrimaryKeySelective"
  ]
}
```

当前只显示历史案例数量，浪费了这些可解释字段。

### 日志 evidence 结构

相关文件：

- `tools/log_search.py`

日志 evidence 已包含：

- `reason_code`
- `diagnostic_scope`
- `root_cause_confirmed`
- `plan`
- `attempts`
- `hits`

其中 `hits` 最多保留 20 条，`attempts` 记录每轮查询模式、时间窗、服务、traceId/requestId、关键词、命中数和错误。

因此后端具备生成“日志命中详情”和“已尝试检索策略”的条件，不应让用户只看到 `Found 4 diagnostic log hits`。

## 追加目标

- 将技术支持 agent 的最终输出从“摘要 + 状态”升级为“可执行诊断报告”。
- 网页端和企微端使用同一个后端结构化报告，避免两端展示逻辑割裂。
- 展开日志命中详情，不能让用户看到内部英文摘要。
- 展开历史参考案例，脱敏业务 ID，但展示 root cause、temporary solution、related code。
- 根据问题类型给出可立即处理、根因验证路径和长期修复建议。
- 保持旧 API 字段兼容，新增字段不破坏已有调用方。

## 追加非目标

- 不让 LLM 自由决定 report 结构。
- 不把历史案例当作当前事实。
- 不展示历史案例中的 patientId / orderId / traceId / requestId 具体值。
- 不新增复杂多轮自动追查闭环。
- 不修改业务后端仓库。

## 方案比较

### 方案 A：新增统一 DiagnosisReport 展示层，推荐

实现路径：

- 新增 `DiagnosisReport` / `ReportItem` 模型。
- 新增 `DiagnosisReportBuilder`，基于 `DiagnosisResponse + evidence` 构建结构化报告。
- `DiagnosisResponse` 新增可选 `report` 字段。
- 网页端和企微端优先渲染 `report`。
- 无 report 时 fallback 当前逻辑。

优点：

- 网页和企微展示一致。
- 后端统一控制脱敏、证据边界和展示丰富度。
- LLM 失败时仍能生成可用报告。
- 便于单元测试，避免展示规则散落在多个端。

风险：

- 需要新增模型、builder、前端渲染和企微 formatter 改造。
- 初版规则可能还需根据真实演示反馈微调文案。

### 方案 B：只增强网页和企微 formatter

实现路径：

- 网页端解析 `evidence` 并展开。
- 企微端继续维护自己的 formatter。

优点：

- 改动较小。

风险：

- 两端逻辑重复。
- API 仍缺少“报告结构”。
- 后续新增入口还会重复实现。

### 方案 C：只改 LLM prompt

实现路径：

- 要求 LLM 输出“解决方案、历史参考、证据缺口”等完整结构。

优点：

- 成本最低。

风险：

- 输出稳定性差。
- 仍可能把历史案例误写为当前事实。
- 不利于网页和企微一致展示。

## 推荐架构

```text
DiagnosisRuntimeGraph
  -> 收集 evidence
  -> DiagnosisSynthesizer 生成可信诊断等级
  -> DiagnosisReportBuilder 生成用户可读报告
  -> DiagnosisResponse.report
  -> Web / WeChat 分别渲染 report
```

### 模块边界

#### EvidenceBundleBuilder

继续负责：

- evidence 分类。
- `verified / probable / insufficient` 等级计算。
- `evidence_grade_reasons` 生成。

不负责：

- 前端展示文案。
- 企微消息分块。
- 解决方案组织。

#### DiagnosisSynthesizer

继续负责：

- `summary`
- `confidence`
- `diagnosis_level`
- `evidence_grade`
- `next_actions`

不继续扩展为完整报告生成器，避免职责膨胀。

#### DiagnosisReportBuilder

新增职责：

- 将 `DiagnosisResponse.evidence` 转为用户可读报告。
- 统一处理日志、人类可读证据、历史案例、代码候选、解决方案、证据缺口。
- 执行历史案例 ID 脱敏。
- 对内部摘要做翻译，例如 `Found 4 diagnostic log hits`。

#### Web

`static/index.html`：

- 有 `data.report` 时优先 `renderReport(data.report)`。
- 无 report 时 fallback 当前 `render(data)`。
- report 使用 Markdown renderer 展示。

#### WeChat

`WeChatOutputFormatter`：

- 有 `response.report` 时优先渲染 report。
- 根据企微长度限制分块。
- 无 report 时 fallback 当前 formatter。

## 接口与数据模型

建议新增模型：

```python
class ReportItem(BaseModel):
    title: str
    detail: str = ""
    source: str = ""
    confidence: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class DiagnosisReport(BaseModel):
    title: str = "技术支持诊断报告"
    conclusion: str = ""
    status: str = ""
    verified_evidence: list[ReportItem] = Field(default_factory=list)
    historical_references: list[ReportItem] = Field(default_factory=list)
    code_candidates: list[ReportItem] = Field(default_factory=list)
    immediate_actions: list[str] = Field(default_factory=list)
    verification_steps: list[str] = Field(default_factory=list)
    long_term_fixes: list[str] = Field(default_factory=list)
    evidence_gaps: list[str] = Field(default_factory=list)
    required_inputs: list[str] = Field(default_factory=list)
```

`DiagnosisResponse` 新增：

```python
report: DiagnosisReport | None = None
```

旧字段保持不变：

- `summary`
- `confidence`
- `diagnosis_level`
- `evidence_grade`
- `stage`
- `evidence`
- `missing_slots`
- `next_actions`
- `deep_report_paths`

## 展示结构

### 网页端

展示顺序：

```text
诊断结论
判断状态
已验证证据
历史参考案例
候选代码路径
可立即处理
根因验证路径
长期修复建议
证据缺口
需要补充的信息
```

### 企微端

企微需要更紧凑，可合并为：

```text
【诊断结论】
【已验证证据】
【历史参考】
【处理建议】
【证据缺口】
```

其中“处理建议”合并：

- `immediate_actions`
- `verification_steps`
- `long_term_fixes`

## 报告生成规则

### 结论生成

优先使用 `response.summary`，但需要拦截内部摘要。

如果 summary 匹配：

```text
Found N diagnostic log hits
已验证证据显示：Found N diagnostic log hits
```

应转为：

```text
日志已命中 N 条与当前问题相关的记录，说明当前时间窗内确实存在相关异常；根因仍需结合异常栈、耗时字段、上游返回和调用链继续确认。
```

如果 `diagnosis_level=probable`：

```text
当前为根因倾向 / 初步判断，尚未完成当前业务对象的日志或数据库直接验证。
```

如果 `diagnosis_level=insufficient`：

```text
当前证据不足，需要补充关键信息或恢复工具后继续验证。
```

### 日志证据

`log` evidence 展示：

```text
日志：命中 4 条相关记录
- 命中查询：服务=ares-api，关键词=generateRegisterNo、timeout，时间窗=今天上午
- 日志1：时间=...，服务=ares-api，traceId=...，摘要=...
- 日志2：时间=...，服务=ares-api，摘要=...
- 已执行 14 轮日志查询 fallback
```

规则：

- 最多展示 3 条 hit。
- 日志 message 需要截断，避免企微超长。
- 不展示内部 raw JSON 全量内容。
- `log_context_found` 不写成根因已验证，只写“上下文日志命中”。

### 历史案例

历史案例最多展示 3 条。

对于 JSON 历史案例：

```text
DEN-26993：医生提交重启订单报错
根因模式：baseInfo.clinicalSituation 超过 ace_patients_visit.clinical_situation 字段容量导致保存失败
临时处理：缩短阶段临床情况后重新提交
相关代码：VisitOrderController.addVisitBraceOrder、VisitOrderFacadeService.saveVisitBraceOrder
```

对于知识库检索历史案例：

- 使用 `source_key` 作为标题前缀。
- 使用 `content_preview` 提取前几行作为 detail。
- 不展示历史业务 ID。

脱敏规则：

- 历史案例中的 `patientId/orderId/traceId/requestId` 具体值必须脱敏。
- 可以展示 case_key、标题、根因模式、处理方式、表名、字段名、类名、方法名。
- 当前用户输入中的业务 ID 可以展示，因为它属于当前 case。

### 代码候选

Graphify evidence 展示：

```text
代码图谱：定位 20 个候选模块
- api_componentapi.ComponentAPI.java
- TimeoutWorker.java
- SfExpressRpcApi.java
```

规则：

- 明确写“候选”。
- 最多展示 5 个模块。
- 没有 log/sql 直接证据时，不写成已确认根因。

### 可立即处理

基于问题类型生成。

#### Data too long / clinical_situation

```text
- 先缩短 clinicalSituation / clinical_situation 内容后重试提交。
- 如果页面允许输入超长文本，先在前端或服务端增加长度校验提示。
```

#### 外部接口 timeout / generateRegisterNo

```text
- 先查看命中日志中的异常栈、耗时字段、上游返回码和重试记录。
- 如果确认上游接口慢，先联系上游服务或临时放宽超时阈值需走变更评估。
```

### 根因验证路径

通用规则：

- 有日志命中：按 traceId/requestId 追踪同一次调用链。
- 有 Houyi gap：补充业务锚点后再执行 Houyi 只读模板。
- 有 Graphify 候选：对照候选代码检查调用路径、异常包装和配置。

### 长期修复建议

#### Data too long

```text
- 评估字段扩容，例如 VARCHAR 长度调整或 TEXT。
- 增加前端字数限制。
- 增加服务端入参长度校验和明确错误提示。
- 检查导入 / 重试 / 自动补全路径是否绕过校验。
```

#### Timeout

```text
- 检查 HTTP client connect/read timeout 配置。
- 检查连接池耗尽、线程池等待和重试放大。
- 增加上游接口耗时监控和错误码统计。
- 对非关键链路评估降级、异步化或失败补偿。
```

### 证据缺口

来源：

- `gap` evidence。
- `root_cause_confirmed=false` 的 SQL / log context evidence。

示例：

```text
- Houyi 暂未形成数据库验证证据：当前缺少可确认业务锚点。
- 日志查询条件未命中：需要更准确时间窗或 traceId/requestId。
```

### 需要补充的信息

来源：

- `response.missing_slots`
- gap reason_code
- problem family

示例：

```text
- traceId/requestId
- 准确发生时间
- patientId/orderId/visitId
- 患者姓名或门诊流水号
- 上游接口耗时或响应码
```

## 兜底策略

- LLM 成功：允许 summary 更自然，但 report 结构仍由 `DiagnosisReportBuilder` 生成。
- LLM 失败：report 仍基于 evidence 生成。
- 工具失败：写入 `evidence_gaps` 和 `verification_steps`，不中断 report。
- report 构建失败：fallback 到旧 `summary + next_actions`。
- 没有历史案例：不显示历史参考或显示“未找到高可信历史参考”。
- 没有日志命中：不显示“已验证证据：日志命中”，改写入证据缺口。

## 测试策略

### 模型测试

- `DiagnosisReport` 默认值和序列化。
- `DiagnosisResponse(report=...)` 兼容旧字段。

### DiagnosisReportBuilder 测试

- log hit -> 展示人话日志证据，不出现 `Found x diagnostic log hits`。
- historical case JSON -> 展示 `DEN-26993` 的 `root_cause`、`temporary_solution`、`related_code`。
- Data too long -> 给出临时处理和长期修复建议。
- timeout -> 给出日志 / APM / HTTP client / 上游接口验证建议。
- gaps -> 进入 `evidence_gaps` 和 `required_inputs`。
- historical case 脱敏：历史 `patientId/orderId/traceId/requestId` 不出现在 report。

### API 测试

- `/api/support/diagnose` 返回 `report`。
- `/api/support/diagnose/stream` final event data 返回 `report`。
- 旧字段仍存在。

### 前端测试 / 静态检查

- `static/index.html` 包含 `renderReport`。
- 有 report 时优先展示 `report`。
- 无 report 时 fallback 当前 `render(data)`。

### 企微 formatter 测试

- `WeChatOutputFormatter` 优先渲染 `response.report`。
- 历史案例详情可见但敏感 ID 不可见。
- 日志命中详情可见。
- 不出现 `Found x diagnostic log hits`。

### 全量回归

```powershell
python -m unittest discover tests
```

## 追加验收标准

- AC9：网页端展示具体日志命中详情，不再显示内部摘要 `Found x diagnostic log hits`。
- AC10：网页端展示最多 3 条历史参考案例，包含根因模式、临时处理和相关代码，且历史业务 ID 脱敏。
- AC11：企微端和网页端基于同一个 `DiagnosisResponse.report`，信息结构一致。
- AC12：timeout 场景给出可立即处理、根因验证路径和长期修复建议。
- AC13：Data too long 场景给出临时处理、字段验证路径和长期修复建议。
- AC14：`report` 构建不依赖 LLM；LLM 不可用时仍能返回可读报告。
- AC15：普通接口和流式接口 final payload 都包含 `report`。

## 追加实施建议

建议作为 LSMES-663 的后续增强任务执行：

1. 新增 `ReportItem` / `DiagnosisReport` 模型。
2. 新增 `services/diagnosis_report_builder.py`。
3. 在 `DiagnosisSynthesizer.synthesize()` 或 runtime synthesize 后填充 `response.report`。
4. 改造 `static/index.html`：有 report 时优先 `renderReport(report)`。
5. 改造 `WeChatOutputFormatter`：有 report 时优先 report 分块渲染。
6. 补充模型、report builder、API、stream、前端静态和企微 formatter 测试。
7. 全量执行 `python -m unittest discover tests`。
