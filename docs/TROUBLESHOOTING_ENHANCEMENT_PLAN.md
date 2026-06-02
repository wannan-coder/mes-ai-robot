# 线上问题排查 Agent 增强方案

## 一、现状分析

### 当前能力
| 能力 | 实现状态 | 说明 |
|------|----------|------|
| 文本搜索 | ✅ 已实现 | `CodeSearchTool` 支持 ripgrep |
| 线索提取 | ✅ 已实现 | orderId, API 路径, 时间窗口 |
| 代码定位 | ⚠️ 部分 | 仅定位文件，无法理解逻辑 |

### 关键差距
用户问题示例：
> 加工单膜片代码为5KS，但信息单代码为4KP，内外标签型号都是A4

需要回答：
1. 每个接口的膜片代码从哪个数据库表/字段读取？
2. 各接口的取值逻辑是什么？
3. 为什么会出现不一致？

---

## 二、增强方案设计

### 2.1 Java AST 解析模块

**目标：** 解析 Java 文件，提取方法签名、调用关系、参数传递

**技术选型：**
- `javalang` - Python Java 解析库
- 或 `tree-sitter-java` - 更高性能的解析器

**实现文件：** `tools/java_ast_parser.py`

```python
# 核心类设计
class JavaASTParser:
    """Java 源码 AST 解析器"""
    
    def parse_file(self, file_path: str) -> JavaClass:
        """解析 Java 文件，返回类结构"""
        
    def extract_method_calls(self, method_name: str) -> list[MethodCall]:
        """提取指定方法的所有调用点"""
        
    def find_field_assignments(self, field_name: str) -> list[Assignment]:
        """查找字段赋值语句"""
        
    def extract_return_statements(self, method_name: str) -> list[ReturnStmt]:
        """提取方法的返回语句"""

class JavaClass:
    """Java 类结构"""
    class_name: str
    package: str
    imports: list[str]
    fields: list[JavaField]
    methods: list[JavaMethod]
    annotations: list[str]

class JavaMethod:
    """Java 方法结构"""
    name: str
    return_type: str
    parameters: list[Parameter]
    body: str
    method_calls: list[MethodCall]
    annotations: list[str]
```

**使用示例：**
```python
parser = JavaASTParser()
java_class = parser.parse_file("D:/gitlab/ls-wb/ordermanager/.../PrintLabelsServiceImpl.java")

# 查找 getInnerLabels 方法
method = java_class.find_method("getInnerLabels")

# 提取方法调用链
calls = parser.extract_method_calls("getInnerLabels")
# 返回: [diaphragmService.getDiaphragmDtoInfoV1(...), completionDiaphragmDtoInfos(...)]
```

---

### 2.2 数据库查询验证模块

**目标：** 集成 Houyi MCP，执行只读 SQL 查询验证数据

**实现文件：** `tools/database_verifier.py`

```python
class DatabaseVerifier:
    """数据库验证工具"""
    
    def __init__(self, cluster_name: str = "MES"):
        self.cluster_name = cluster_name
    
    async def query_order_info(self, order_id: int) -> dict:
        """查询订单基本信息"""
        sql = f"""
        SELECT id, no, diaphragm_code, soft_diaphragm_code, 
               is_support_soft_diaphragm, product_model
        FROM ace_patients_visit_order 
        WHERE id = {order_id}
        """
        result = await self._execute_sql(sql)
        return self._parse_result(result)
    
    async def query_plan_info(self, order_id: int) -> dict:
        """查询动画方案（含软硬膜临界点）"""
        sql = f"""
        SELECT order_id, soft_hard_criticality_steps, total_steps
        FROM ace_patients_visit_order_plan 
        WHERE order_id = {order_id}
        """
        return await self._execute_sql(sql)
    
    async def query_work_order(self, order_id: int) -> list[dict]:
        """查询工单步骤信息"""
        sql = f"""
        SELECT id, plan_top_no, plan_bottom_no, hybrid_produce_type
        FROM ace_patient_work_order 
        WHERE order_id = {order_id}
        """
        return await self._execute_sql(sql)
    
    async def _execute_sql(self, sql: str) -> dict:
        """通过 Houyi MCP 执行 SQL"""
        # 调用 mcp__houyimcp__query_sql
        pass
```

---

### 2.3 调用链追踪模块

**目标：** 从 Controller 到 DAO 层追踪数据流

**实现文件：** `tools/call_chain_tracer.py`

```python
class CallChainTracer:
    """Java 方法调用链追踪器"""
    
    def __init__(self, code_roots: list[str]):
        self.code_roots = code_roots
        self.ast_parser = JavaASTParser()
        self.method_index: dict[str, list[str]] = {}
    
    def build_method_index(self):
        """构建方法索引（启动时执行一次）"""
        for root in self.code_roots:
            for java_file in Path(root).rglob("*.java"):
                java_class = self.ast_parser.parse_file(java_file)
                for method in java_class.methods:
                    key = f"{java_class.class_name}.{method.name}"
                    self.method_index[key] = str(java_file)
    
    def trace_from_controller(
        self, 
        controller_class: str, 
        method_name: str,
        max_depth: int = 10
    ) -> CallChain:
        """从 Controller 方法开始追踪"""
        
        chain = CallChain(root_method=f"{controller_class}.{method_name}")
        self._trace_recursive(chain, controller_class, method_name, depth=0, max_depth=max_depth)
        return chain
    
    def _trace_recursive(self, chain, class_name, method_name, depth, max_depth):
        """递归追踪方法调用"""
        if depth >= max_depth:
            return
        
        # 找到类文件
        file_path = self._find_class_file(class_name)
        if not file_path:
            return
        
        # 解析方法
        java_class = self.ast_parser.parse_file(file_path)
        method = java_class.find_method(method_name)
        if not method:
            return
        
        # 提取方法调用
        for call in method.method_calls:
            chain.add_call(
                caller=f"{class_name}.{method_name}",
                callee=call.full_name,
                file_path=file_path,
                line_number=call.line,
                snippet=call.snippet
            )
            
            # 递归追踪
            self._trace_recursive(chain, call.class_name, call.method_name, depth + 1, max_depth)

@dataclass
class CallChain:
    """调用链结构"""
    root_method: str
    calls: list[CallNode] = field(default_factory=list)
    
    def add_call(self, caller, callee, file_path, line_number, snippet):
        self.calls.append(CallNode(
            caller=caller,
            callee=callee,
            file_path=file_path,
            line_number=line_number,
            snippet=snippet
        ))
    
    def to_mermaid(self) -> str:
        """生成 Mermaid 流程图"""
        lines = ["graph TD"]
        for call in self.calls:
            lines.append(f'    {call.caller} --> {call.callee}')
        return "\n".join(lines)
```

**使用示例：**
```python
tracer = CallChainTracer(code_roots=["D:/gitlab/ls-wb"])
tracer.build_method_index()

chain = tracer.trace_from_controller(
    controller_class="PrintLabelsController",
    method_name="getInnerLabels"
)

print(chain.to_mermaid())
# 输出：
# graph TD
#     PrintLabelsController.getInnerLabels --> PrintLabelsServiceImpl.getInnerLabels
#     PrintLabelsServiceImpl.getInnerLabels --> DiaphragmServiceImpl.getDiaphragmDtoInfoV1
#     DiaphragmServiceImpl.getDiaphragmDtoInfoV1 --> DiaphragmServiceImpl.setDiaphragmList
```

---

### 2.4 报告生成器模块

**目标：** 生成结构化排查报告

**实现文件：** `tools/report_generator.py`

```python
class TroubleshootingReportGenerator:
    """问题排查报告生成器"""
    
    def __init__(self):
        self.sections: list[ReportSection] = []
    
    def generate(self, investigation_result: dict) -> str:
        """生成完整报告"""
        report = Report()
        
        # 1. 问题概述
        report.add_section(self._build_overview(investigation_result))
        
        # 2. 接口分析
        report.add_section(self._build_api_analysis(investigation_result))
        
        # 3. 数据流分析
        report.add_section(self._build_data_flow(investigation_result))
        
        # 4. 数据库验证
        report.add_section(self._build_db_verification(investigation_result))
        
        # 5. 根因分析
        report.add_section(self._build_root_cause(investigation_result))
        
        # 6. 建议修复
        report.add_section(self._build_recommendations(investigation_result))
        
        return report.to_markdown()
    
    def _build_api_analysis(self, result: dict) -> ReportSection:
        """构建接口分析章节"""
        content = []
        
        for api in result.get("related_apis", []):
            content.append(f"### {api['path']}")
            content.append(f"- **方法**: `{api['method']}`")
            content.append(f"- **实现类**: `{api['impl_class']}`")
            content.append(f"- **膜片取值逻辑**:")
            content.append(f"  ```java")
            content.append(f"  {api['diaphragm_logic']}")
            content.append(f"  ```")
            content.append("")
        
        return ReportSection(title="接口分析", content="\n".join(content))
```

**报告模板结构：**
```markdown
# 问题排查报告：膜片代码不一致

## 1. 问题概述
- **订单ID**: 199830
- **症状**: 加工单5KS，信息单4KP，标签A4
- **预期**: 应全部为5KS

## 2. 接口分析

### 2.1 加工单接口 (`/api/v1/workOrder/doPrintWorkOrder`)
- **实现类**: `OrderManagerController`
- **膜片取值来源**: 直接从 `ace_patients_visit_order.diaphragm_code`
- **取值逻辑**: 无软硬膜判断，直接读取订单表

### 2.2 内标签接口 (`/api/v1/printLabels/getInnerLabels`)
- **实现类**: `PrintLabelsServiceImpl`
- **膜片取值来源**: `DiaphragmServiceImpl.getDiaphragmDtoInfoV1()`
- **取值逻辑**: 
  - 查询 `soft_hard_criticality_steps`
  - 根据 Hybrid 枚举映射产品型号

## 3. 数据流分析
```mermaid
graph TD
    A[Controller] --> B[Service]
    B --> C[数据库查询]
    C --> D[业务逻辑判断]
    D --> E[返回结果]
```

## 4. 数据库验证
| 字段 | 实际值 | 预期值 |
|------|--------|--------|
| `diaphragm_code` | 5KS | 5KS |
| `soft_hard_criticality_steps` | 20 | - |

## 5. 根因分析
**主要原因**: 标签接口使用了 HybridDiaphragmEnum 枚举映射，
导致 productId=xxx 的订单显示为 A4 型号

## 6. 建议修复
1. 检查 `HybridDiaphragmEnum` 枚举定义
2. 验证 productId 与膜片代码的映射关系
3. 统一各接口的膜片取值逻辑
```

---

## 三、集成到 Agent

修改 `agents/online_issue_troubleshooting.py`：

```python
class OnlineIssueTroubleshootingAgent:
    def __init__(self, llm, code_roots: list[str] = None):
        self.llm = llm
        self.code_roots = code_roots or self._default_search_roots()
        
        # 新增组件
        self.ast_parser = JavaASTParser()
        self.call_tracer = CallChainTracer(self.code_roots)
        self.db_verifier = DatabaseVerifier()
        self.report_generator = TroubleshootingReportGenerator()
        
        # 构建索引
        self.call_tracer.build_method_index()
    
    async def process(self, state: dict) -> dict:
        # 1. 提取线索
        clues = await self.extract_clues(user_message)
        
        # 2. 定位相关接口
        api_entries = await self.locate_related_apis(clues)
        
        # 3. 追踪调用链
        for api in api_entries:
            call_chain = self.call_tracer.trace_from_controller(
                api.controller_class, api.method_name
            )
            api.call_chain = call_chain
        
        # 4. 数据库验证
        if clues.business_ids.get("orderId"):
            db_result = await self.db_verifier.query_order_info(
                clues.business_ids["orderId"]
            )
        
        # 5. 生成报告
        report = self.report_generator.generate({
            "clues": clues,
            "api_entries": api_entries,
            "db_result": db_result,
            "call_chains": [api.call_chain for api in api_entries]
        })
        
        return {
            **state,
            "sub_results": {
                **state.get("sub_results", {}),
                "online_issue_troubleshooting": report
            }
        }
```

---

## 四、依赖安装

```bash
pip install javalang tree-sitter-java
```

---

## 五、环境配置

```bash
# .env 添加
TROUBLESHOOTING_CODE_ROOTS=D:/gitlab/ls-wb;D:/gitlab/ls-wb-mcp-server
HOUYI_DEFAULT_CLUSTER=MES
```
