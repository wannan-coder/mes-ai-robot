# AGENTS.md - mes-ai-robot

## 项目概述

`mes-ai-robot` 是基于 LangGraph + FastAPI 的技术支持/客服多 Agent 服务。当前包含 Supervisor 路由、企业微信接入、线上问题排查、Graphify/Serena/Houyi 工具封装与本地记忆组件。

## 技术栈

- Python 3.11+
- FastAPI + Uvicorn
- LangGraph StateGraph
- Pydantic v2
- unittest
- Redis / FAISS 可选
- Graphify / Serena / Houyi 作为外部诊断工具

## 常用命令

```powershell
pip install -r requirements.txt
python -m api.main
python -m unittest discover tests
```

## 代码结构

```text
agents/          # Agent 入口与兼容路由
api/             # FastAPI router
models/          # Pydantic / dataclass 数据模型
services/        # Runtime、状态聚合、业务服务
tools/           # 外部工具封装与安全模板
tests/           # unittest 测试
data/            # 本地案例卡等静态诊断数据
docs/            # 设计与维护文档
```

## 实现约束

- 新增线上诊断能力优先落在 `SupportDiagnosisAgent + DiagnosisRuntime`，不要继续膨胀旧 `OnlineIssueTroubleshootingAgent`。
- `OnlineIssueTroubleshootingAgent` 保留为兼容入口，失败时可 fallback 到旧逻辑。
- 默认不执行生产 SQL；Houyi 查询必须走受控模板，并由显式 `allow_sql=true` 开启。
- 默认不访问日志平台；日志检索必须由显式 `allow_log_search=true` 开启。
- Graphify、Houyi、日志、Serena 不可用时返回 evidence gap，不应导致主流程崩溃。
- 不在本仓库任务中修改 `code/dentalx-backend`、`code/ls-wb` 等业务仓库。

## 测试约束

- 当前项目使用 `unittest`，新增测试放在 `tests/`。
- 任务级验证使用 `python -m unittest tests.<module>`。
- 最终统一校验使用 `python -m unittest discover tests`。
