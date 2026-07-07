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
