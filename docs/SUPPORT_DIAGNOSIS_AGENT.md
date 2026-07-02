# 技术支持诊断 Agent

`SupportDiagnosisAgent` 是技术支持诊断的新入口，内部通过 `DiagnosisRuntime` 串联 CaseBuilder、历史案例、GraphRAG、日志检索、Houyi 模板和诊断汇总节点。

## 接口

```http
POST /api/support/diagnose
```

请求示例：

```json
{
  "message": "患者许欢提交重启订单报错，提示 Data too long for column clinical_situation",
  "source": "chat",
  "attachments": [],
  "options": {
    "allow_sql": false,
    "allow_log_search": false,
    "allow_deep_investigation": false
  }
}
```

## Runtime 流程

1. `CaseBuilder` 抽取时间窗口、业务 ID、traceId、错误类型、字段名等线索。
2. `HistoricalCaseRetriever` 从 `data/historical_cases` 召回本地历史案例。
3. `GraphRAGLocator` 调用 Graphify 定位候选代码、接口和表字段。
4. `LogSearchNode` 在 `allow_log_search=true` 时检索日志；当前默认实现为 stub。
5. `HouyiSQLVerifier` 在 `allow_sql=true` 时执行受控 SQL 模板。
6. `DiagnosisSynthesizer` 聚合 evidence，输出摘要、置信度、缺失线索和下一步建议。

## Evidence 类型

- `historical_case`: 历史案例命中
- `graph`: Graphify / GraphRAG 定位结果
- `code`: 源码定位结果
- `log`: 日志证据
- `sql`: Houyi 只读模板结果
- `jira`: Jira 信息
- `gap`: 工具不可用、权限关闭或线索缺失

## 安全默认值

- 默认不执行 Houyi SQL。
- 默认不访问日志平台。
- 默认不触发深度排查 skill。
- Graphify / Houyi / 日志不可用时返回 evidence gap，不让主流程崩溃。

## 维护命令

```powershell
python -m unittest tests.test_support_diagnosis_mvp
python -m unittest discover tests
```
