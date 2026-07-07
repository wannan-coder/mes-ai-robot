# 技术支持诊断 Markdown 渲染与流式输出执行结果

## 执行概览

- 代码变更子仓库清单：
  - `code/mes-ai-robot`
- 已新增步骤级诊断流事件模型 `DiagnosisStreamEvent`。
- 已新增 `DiagnosisRuntimeGraph.run_stream()`，按现有诊断节点顺序输出 `started/step/final/error`。
- 已新增 `POST /api/support/diagnose/stream` SSE 接口，保留原 `POST /api/support/diagnose`。
- 已完善前端 Markdown 渲染，支持标题、加粗、行内代码、代码块、列表与段落。
- 已让前端优先使用流式诊断，并在不可用时 fallback 到普通诊断接口。
- 已补充模型、runtime graph、stream API 单元测试。

## 验证结果

- `python -m unittest tests.test_support_diagnosis_models`：通过。
- `python -m unittest tests.test_diagnosis_runtime_graph`：通过。
- `python -m unittest tests.test_support_api tests.test_support_diagnosis_stream`：通过。
- `python -m unittest tests.test_support_diagnosis_models tests.test_diagnosis_runtime_graph tests.test_support_api tests.test_support_diagnosis_stream`：通过，28 tests。
- `python -m unittest discover tests`：通过，108 tests。
- `python scripts\support_diagnosis_readiness.py`：通过，`status=ok`；optional 中 `log_search_configured=false` 为旧 HTTP 日志 adapter 配置检查缺口。
- TestClient 冒烟：
  - `GET /health` 返回 `{"status": "healthy", "version": "1.0.0"}`。
  - `POST /api/support/diagnose/stream` 返回 200，并包含 `event: started`、`event: step`。

## 说明

- 本次未引入前端框架或 CDN，Markdown renderer 为页面内轻量实现，并先进行 HTML escape。
- stream 是诊断步骤级流式，不是 LLM token 级流式。
- 前端 fallback 路径会在 stream 失败、浏览器不支持 `ReadableStream` 或流式响应缺少 final 时调用原普通接口。
