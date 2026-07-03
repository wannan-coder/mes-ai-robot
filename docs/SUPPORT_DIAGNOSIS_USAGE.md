# 技术支持诊断 Agent 使用说明

这份文档面向使用新版 `/api/support/diagnose` 的技术支持同学和项目评审者，说明当前 Agent 能输入什么、如何提问、返回结果怎么看，以及不接日志系统时还能做到什么。

## 适用场景

适合输入以下类型的问题：

- MES 线上报错、异常、超时、状态不一致。
- 某个患者、订单、任务、接口、traceId 相关问题。
- Java/Python/SQL 报错中包含字段名、表名、类名、方法名。
- 需要结合历史案例、排障文档和代码位置做初步定位的问题。

不适合直接输入：

- 完全没有线索的描述，例如“系统有问题”。
- 需要人工权限审批、生产写操作、数据修复的请求。
- 图片截图内容。当前 `attachments` 是预留字段，不做图片/OCR 解析。

## 当前支持的输入类型

| 类型 | 当前状态 |
|------|----------|
| 自然语言文本 | 支持 |
| JSON 请求 | 支持 |
| 图片/截图 | 暂不解析 |
| 日志文件附件 | 暂不解析 |
| 多轮补充同一 case | 后续规划，当前以单次诊断为主 |

## 推荐输入格式

推荐一次性提供尽量多的锚点：

```text
时间：2026-07-03 10:20 左右
对象：患者许欢 / orderId=xxx / traceId=xxx
操作：提交重启订单
现象：接口返回 500
报错：Data too long for column clinical_situation
影响：该患者无法提交，其他患者暂未确认
```

也可以直接写成自然语言：

```text
今天 10:20 左右，患者许欢提交重启订单时报 500，提示 Data too long for column clinical_situation，没有 traceId，麻烦帮忙定位可能代码入口和下一步排查方向。
```

## 好输入示例

```text
2026-07-03 10:20~10:30，patientId=12345，提交重启订单失败，traceId=abc-001，接口 /api/restartOrder/submit 返回 500，日志里看到 Data too long for column clinical_situation。
```

为什么好：包含时间、业务 ID、traceId、接口、错误信息，Agent 可以同时查历史 case、知识库、Graphify，并在允许时查日志/Houyi。

```text
患者许欢提交重启订单报错，字段 clinical_situation 超长。没有 traceId，只知道是今天上午出现的。
```

为什么可用：虽然缺 traceId，但有业务动作、字段名、时间范围和症状，Agent 可以先用知识库和 Graphify 定位候选代码，再提示补 traceId 或具体时间。

## 差输入示例

```text
线上有问题，帮我看看。
```

问题：没有时间、业务对象、接口、traceId、错误信息，Agent 会返回 `need_more_info` 和 `missing_slots`。

```text
这个患者不行。
```

问题：没有说明哪个患者、什么操作、什么错误、什么时候发生，无法形成有效 case。

## 调用示例

```powershell
curl -X POST http://localhost:8000/api/support/diagnose `
  -H "Content-Type: application/json" `
  -d '{"message":"患者许欢提交重启订单报错，提示 Data too long for column clinical_situation","source":"chat","attachments":[],"options":{"allow_sql":false,"allow_log_search":false,"allow_deep_investigation":false}}'
```

需要启用日志检索时：

```json
{
  "message": "2026-07-03 10:20 traceId=abc-001 提交重启订单 500",
  "source": "chat",
  "attachments": [],
  "options": {
    "allow_log_search": true,
    "allow_sql": false,
    "allow_deep_investigation": false
  }
}
```

需要启用 Houyi SQL 验证时：

```json
{
  "message": "orderId=ORD123 提交重启订单状态不一致，请只读验证订单状态",
  "source": "chat",
  "attachments": [],
  "options": {
    "allow_log_search": false,
    "allow_sql": true,
    "allow_deep_investigation": false
  }
}
```

`allow_sql=true` 只代表允许执行受控模板，不代表 Agent 可以执行任意 SQL。

## 返回字段怎么读

| 字段 | 怎么理解 |
|------|----------|
| `summary` | 当前最可能的诊断摘要 |
| `confidence` | 置信度，证据越完整越高 |
| `stage` | `diagnosed` 表示已有初步诊断；`need_more_info` 表示线索不足 |
| `evidence` | Agent 使用了哪些证据，例如历史案例、知识库、Graphify、日志、Houyi、gap |
| `missing_slots` | 还需要补什么，例如时间、traceId、业务 ID、接口、完整报错 |
| `next_actions` | 技术支持下一步应该补充、验证或升级处理的动作 |

## 缺失线索怎么补

如果返回 `missing_slots`，优先补以下信息：

1. 发生时间或时间范围。
2. traceId/requestId。
3. 业务 ID，例如 patientId、orderId、taskId。
4. 接口路径或页面操作。
5. 完整错误信息。
6. 是否稳定复现、影响范围有多大。

补充信息越接近真实生产锚点，Agent 越容易把历史 case、知识库、Graphify 和可选日志串起来。

## 不接日志系统时能做什么

即使暂时不接日志系统，Agent 仍然可以：

- 从自然语言中抽取结构化线索。
- 检索历史 case。
- 检索 SQLite FTS5/BM25 知识库。
- 查询 Graphify 代码图谱，给出候选代码入口和相关文件。
- 输出缺失线索和下一步排查建议。
- 保存本次 case 和 evidence，供后续相似问题复用。

不能做的是：

- 不能验证实时生产日志里是否真的发生了该错误。
- 不能根据 traceId 拉取完整链路日志。
- 不能用日志命中结果提高实时诊断置信度。

这种状态适合做“初步定位和证据缺口报告”，接入日志后才能形成更完整的生产排障闭环。

## 接入日志/Houyi 后增强什么

日志接入后：

- 可以按 traceId、时间窗口、关键词检索生产日志。
- 可以验证错误是否真实发生。
- 可以补充服务名、接口、堆栈、上下游调用等 evidence。

Houyi 接入后：

- 可以在白名单模板内做只读状态验证。
- 可以验证订单、任务、患者相关状态是否符合预期。
- 可以把 SQL 验证结果作为 sql evidence。

两者都默认关闭，需要显式授权开关和部署环境配置。

## 知识库如何继续补充

当前建议三种收敛方式：

1. 把确定的历史问题整理成 JSON，放入 `data/historical_cases/`。
2. 把排障文档、triage 报告、复盘结论整理成 Markdown，通过 `KnowledgeIngestor.ingest_markdown_docs()` 写入知识库。
3. 对单条知识直接调用 `KnowledgeStore.upsert_document()`。

不要一开始就扩成很大的企业知识平台。当前目标是让 MES 技术支持常见问题能被稳定召回、能解释来源、能持续沉淀。

## 常见问题

### 用户必须提供很多信息吗？

不必须一次性提供全部信息，但至少要有可检索锚点。比如字段名、接口、错误信息、业务动作、患者/订单、时间范围中有两三项，Agent 就可以开始查历史 case、知识库和代码图谱。

### 为什么自然语言还要补 traceId？

自然语言可以启动诊断，但 traceId 是连接生产日志的关键锚点。没有 traceId 时，Agent 仍能做初步定位；有 traceId 时，日志 evidence 会更强。

### 记忆对后续使用有帮助吗？

有。每次诊断完成后，`DiagnosisStore` 会保存 case、evidence 和工具调用信息。之后遇到相似输入时，`memory_load` 可以召回相似 case，作为本次诊断 evidence。

### 当前前端能直接用吗？

当前 `static/index.html` 是旧 `/api/chat` 测试页，不是新版诊断工作台。新版诊断接口请通过 Swagger、curl 或 HTTP 客户端调用。后续可以单独改造前端。
