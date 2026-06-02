# 技术方案：基于 Serena + Graphify 的膜片代码自动分析

## 一、现有资源盘点

### 1.1 ls-wb 代码仓库 (D:\gitlab\mes-ai-coding\code\ls-wb)

| 资源 | 路径 | 状态 |
|------|------|------|
| **Serena 配置** | `.serena/project.yml` | ✅ 已配置 Java LSP |
| **Graphify 知识图谱** | `graphify-out/graph.json` | ✅ 已生成 (3.5MB) |
| **代码审查图谱** | `.code-review-graph/graph.db` | ✅ 已生成 (72MB) |
| **额外工作区** | `dentalx-backend` | ✅ 已添加到 Serena |

### 1.2 Graphify 图谱内容

```
graphify-out/
├── graph.json        # 知识图谱数据 (节点 + 边)
├── graph.html        # 可视化 HTML
├── GRAPH_REPORT.md   # 分析报告
├── manifest.json     # 文件清单
└── cost.json         # Token 消耗统计
```

### 1.3 Serena 能力

| 能力 | 说明 |
|------|------|
| **符号定义查找** | `find_symbol` - 查找类/方法定义 |
| **引用查找** | `find_references` - 查找符号使用位置 |
| **调用层级** | `call_hierarchy` - 方法调用链 |
| **类型定义** | `goto_definition` - 跳转到定义 |
| **重命名** | `rename` - 重构支持 |
| **文档提取** | `hover` - 获取符号文档 |

---

## 二、技术方案设计

### 2.1 架构图

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                        Python-impl Agent 系统                               │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│  ┌──────────────────────┐    ┌──────────────────────┐                      │
│  │  用户问题输入        │    │  线索提取            │                      │
│  │  "膜片代码不一致"   │───▶│  orderId=199830     │                      │
│  │                      │    │  workOrderId=10101554│                      │
│  └──────────────────────┘    └──────────┬───────────┘                      │
│                                          │                                  │
│  ┌───────────────────────────────────────▼───────────────────────────┐    │
│  │                     膜片代码分析 Agent                              │    │
│  │  (新建: agents/diaphragm_analyzer.py)                               │    │
│  └───────────────────────────────────────┬───────────────────────────┘    │
│                                          │                                  │
│          ┌───────────────────────────────┼───────────────────────────────┐ │
│          │                               │                               │ │
│          ▼                               ▼                               ▼ │
│  ┌───────────────┐            ┌───────────────┐            ┌─────────────┐│
│  │ Graphify MCP  │            │ Serena MCP    │            │ Houyi MCP   ││
│  │ (图谱查询)    │            │ (代码分析)    │            │ (数据库验证)││
│  └───────┬───────┘            └───────┬───────┘            └──────┬──────┘│
│          │                            │                           │       │
│          ▼                            ▼                           ▼       │
│  ┌───────────────────────────────────────────────────────────────────────┐│
│  │                       分析报告生成器                                  ││
│  │              (tools/report_generator.py)                              ││
│  └───────────────────────────────────────────────────────────────────────┘│
│                                          │                                  │
│                                          ▼                                  │
│                              ┌───────────────────┐                         │
│                              │ 结构化分析报告    │                         │
│                              │ (Markdown/HTML)   │                         │
│                              └───────────────────┘                         │
└─────────────────────────────────────────────────────────────────────────────┘
```

### 2.2 核心组件设计

#### 组件 1: Graphify MCP 客户端

**目标：** 查询已有知识图谱，定位相关接口和代码模块

**文件：** `tools/graphify_client.py`

```python
class GraphifyClient:
    """Graphify 知识图谱查询客户端"""
    
    def __init__(self, graph_path: str):
        """
        Args:
            graph_path: graph.json 文件路径
            例如: D:/gitlab/mes-ai-coding/code/ls-wb/graphify-out/graph.json
        """
        self.graph = self._load_graph(graph_path)
    
    async def find_api_endpoints(self, keyword: str) -> list[dict]:
        """查找与关键词相关的 API 端点
        
        示例: 
            find_api_endpoints("diaphragm") 
            -> 返回所有膜片相关的 Controller 方法
        """
        
    async def find_service_methods(self, class_name: str) -> list[dict]:
        """查找 Service 类中的方法
        
        示例:
            find_service_methods("PrintLabelsServiceImpl")
            -> 返回 getInnerLabels, getOuterLabels 等方法
        """
        
    async def trace_data_flow(self, start_node: str, end_node: str) -> list[dict]:
        """追踪数据流路径
        
        示例:
            trace_data_flow("getInnerLabels", "diaphragm_code")
            -> 返回调用链路
        """
        
    async def get_node_context(self, node_id: str) -> dict:
        """获取节点的完整上下文（连接的其他节点）
        
        返回:
            - 节点定义
            - 入边（调用者）
            - 出边（被调用）
            - 所属社区
        """
```

#### 组件 2: Serena MCP 客户端

**目标：** 利用 Java LSP 进行精确的代码分析

**文件：** `tools/serena_client.py`

```python
class SerenaClient:
    """Serena Java 代码分析客户端"""
    
    async def find_class_definition(self, class_name: str) -> dict:
        """查找类定义
        
        示例:
            find_class_definition("PrintLabelsServiceImpl")
            -> 返回文件路径、行号、类结构
        """
        
    async def find_method_references(self, method_name: str) -> list[dict]:
        """查找方法的所有引用位置
        
        示例:
            find_method_references("getDiaphragmDtoInfoV1")
            -> 返回所有调用此方法的位置
        """
        
    async def get_call_hierarchy(self, method_name: str, direction: str = "incoming") -> list[dict]:
        """获取调用层级
        
        Args:
            direction: "incoming" (调用者) 或 "outgoing" (被调用)
            
        示例:
            get_call_hierarchy("getInnerLabels", "outgoing")
            -> 返回方法内部调用的其他方法
        """
        
    async def extract_method_signature(self, file_path: str, method_name: str) -> dict:
        """提取方法签名和参数
        
        返回:
            - 返回类型
            - 参数列表
            - 注解
        """
        
    async def find_field_usages(self, field_name: str) -> list[dict]:
        """查找字段的所有使用位置
        
        示例:
            find_field_usages("diaphragmCode")
            -> 返回所有读取/写入此字段的位置
        """
```

#### 组件 3: 膜片代码分析 Agent

**目标：** 协调各工具，自动生成分析报告

**文件：** `agents/diaphragm_analyzer.py`

```python
class DiaphragmAnalyzerAgent:
    """膜片代码分析 Agent"""
    
    def __init__(
        self,
        llm: BaseChatModel,
        graphify: GraphifyClient,
        serena: SerenaClient,
        db_verifier: DatabaseVerifier,
    ):
        self.llm = llm
        self.graphify = graphify
        self.serena = serena
        self.db_verifier = db_verifier
    
    async def analyze(self, order_id: int, symptom: str) -> DiaphragmAnalysisReport:
        """执行完整的膜片代码分析"""
        
        # Step 1: 从图谱中定位相关接口
        api_endpoints = await self.graphify.find_api_endpoints("diaphragm")
        
        # Step 2: 使用 Serena 分析每个接口的实现
        for api in api_endpoints:
            call_chain = await self.serena.get_call_hierarchy(
                api["method_name"], 
                direction="outgoing"
            )
            api["call_chain"] = call_chain
        
        # Step 3: 数据库验证
        db_data = await self.db_verifier.query_order_info(order_id)
        
        # Step 4: LLM 分析逻辑差异
        analysis = await self.llm.analyze(
            apis=api_endpoints,
            db_data=db_data,
            symptom=symptom
        )
        
        # Step 5: 生成报告
        return self._generate_report(analysis)
```

---

## 三、实现步骤

### 3.1 Phase 1: 配置 MCP 连接 (1天)

**任务：** 在 Python-impl 中配置 Serena 和 Graphify MCP 客户端

```json
// .claude/settings.json 或 .env
{
  "SERENA_PROJECT_PATH": "D:/gitlab/mes-ai-coding/code/ls-wb",
  "GRAPHIFY_GRAPH_PATH": "D:/gitlab/mes-ai-coding/code/ls-wb/graphify-out/graph.json",
  "TROUBLESHOOTING_CODE_ROOTS": "D:/gitlab/mes-ai-coding/code/ls-wb;D:/gitlab/mes-ai-coding/code/dentalx-backend"
}
```

### 3.2 Phase 2: 实现核心客户端 (2天)

| 文件 | 功能 | 优先级 |
|------|------|--------|
| `tools/graphify_client.py` | 知识图谱查询 | P0 |
| `tools/serena_client.py` | Java 代码分析 | P0 |
| `tools/database_verifier.py` | 数据库验证 | P1 |

### 3.3 Phase 3: 实现 Agent (2天)

| 文件 | 功能 |
|------|------|
| `agents/diaphragm_analyzer.py` | 膜片代码分析 Agent |
| `models/diaphragm_models.py` | 数据模型定义 |
| `tools/report_generator.py` | 报告生成器 |

### 3.4 Phase 4: 集成测试 (1天)

- 测试完整的分析流程
- 优化报告模板
- 添加更多接口支持

---

## 四、快速启用方案 (无需编码)

### 方案 A: 直接使用现有工具

**在 ls-wb 目录下启动 Serena 会话：**

```bash
cd D:/gitlab/mes-ai-coding/code/ls-wb
# 启动 Claude Code，Serena 会自动激活
```

**查询膜片相关代码：**

```
用户: 请分析 getInnerLabels 方法中 diaphragm_code 的取值逻辑

Claude Code (使用 Serena):
1. find_symbol("getInnerLabels") -> 定位方法定义
2. call_hierarchy("getInnerLabels", "outgoing") -> 查看调用链
3. find_references("diaphragmCode") -> 查看字段使用
```

**查询 Graphify 图谱：**

```bash
/graphify query "diaphragm code flow"
```

### 方案 B: 配置 Python-impl 使用远程图谱

在 Python-impl 中配置 Graphify MCP：

```json
// .claude/settings.json
{
  "mcpServers": {
    "graphify": {
      "command": "python",
      "args": ["-m", "graphify.serve", "D:/gitlab/mes-ai-coding/code/ls-wb/graphify-out/graph.json"]
    }
  }
}
```

---

## 五、报告输出模板

```markdown
# 膜片代码不一致问题分析报告

## 1. 问题概述
- **订单ID**: 199830
- **工单ID**: 10101554
- **症状**: 加工单膜片代码5KS，信息单4KP，标签A4

## 2. 接口分析

### 2.1 加工单接口 (`/api/v1/workOrder/doPrintWorkOrder`)
| 项目 | 值 |
|------|-----|
| 实现类 | `OrderManagerController` |
| 方法 | `doPrintWorkOrder` |
| 膜片来源 | `order.getDiaphragmCode()` |
| 取值逻辑 | 直接从订单表读取 |

### 2.2 内标签接口 (`/api/v1/printLabels/getInnerLabels`)
| 项目 | 值 |
|------|-----|
| 实现类 | `PrintLabelsServiceImpl` |
| 方法 | `getInnerLabels` |
| 膜片来源 | `DiaphragmServiceImpl.getDiaphragmDtoInfoV1()` |
| 取值逻辑 | 根据步骤数判断软硬膜 |

## 3. 调用链分析

```
PrintLabelsController.getInnerLabels()
  └─▶ PrintLabelsServiceImpl.getInnerLabels()
       └─▶ DiaphragmServiceImpl.getDiaphragmDtoInfoV1()
            ├─▶ HybridDiaphragmCodeUtils.getHybridDiaphragmEnum()
            └─▶ HybridDiaphragmEnum (枚举映射)
```

## 4. 数据库验证
| 字段 | 实际值 | 来源表 |
|------|--------|--------|
| `diaphragm_code` | 5KS | `ace_patients_visit_order` |
| `soft_hard_criticality_steps` | 20 | `ace_patients_visit_order_plan` |

## 5. 根因分析
[根据以上分析得出结论]

## 6. 修复建议
[提出具体修复方案]
```

---

## 六、下一步行动

| 选项 | 工作量 | 效果 |
|------|--------|------|
| **A. 配置 Graphify MCP** | 0.5天 | Agent 可查询图谱 |
| **B. 实现 Serena 客户端** | 1天 | Agent 可分析代码 |
| **C. 实现完整 Agent** | 3天 | 自动生成报告 |
| **D. 集成 Houyi MCP** | 0.5天 | 支持数据库验证 |

**推荐路径**: A → B → D → C

是否需要我开始实现其中一个选项？
