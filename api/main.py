"""
FastAPI入口 — 提供REST API + SSE流式响应
"""

from __future__ import annotations

import asyncio
import os
import uuid
from contextlib import asynccontextmanager
from typing import Any, AsyncGenerator

# 清除代理设置，修复腾讯云 GLM-5 API 连接问题
# 必须在导入 httpx/langchain 之前设置
os.environ.pop("HTTP_PROXY", None)
os.environ.pop("HTTPS_PROXY", None)
os.environ.pop("ALL_PROXY", None)
os.environ["NO_PROXY"] = "*"

# 修复 OpenMP 库冲突问题（FAISS/NumPy/PyTorch 等库的 OpenMP 冲突）
os.environ["KMP_DUPLICATE_LIB_OK"] = "TRUE"

from dotenv import load_dotenv
from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from memory.working_memory import WorkingMemory
from memory.short_term import ShortTermMemory
from memory.long_term import LongTermMemory
from mcp_local.mcp_server import MCPToolServer, create_default_tools, create_logistics_tools, register_external_tools
from mcp_local.mcp_client import MCPClient
from tracing.otel_config import init_tracer, AgentMetrics
try:
    from api.wechat import router as wechat_router
except ModuleNotFoundError:
    wechat_router = APIRouter()
from api.support import router as support_router
from services.wechat_websocket import WeChatWebSocketService
from services.wechat_ws_config import wechat_ws_config_status

load_dotenv()


# 初始化问题排查工具
def _init_troubleshooting_tools() -> dict[str, Any]:
    """初始化 Graphify、Serena、Houyi 工具"""
    tools = {}

    # Graphify 知识图谱工具
    try:
        from tools.graphify_tool import create_graphify_tool
        graphify_path = os.getenv("GRAPHIFY_GRAPH_PATH")
        tools["graphify"] = create_graphify_tool(graphify_path)
    except Exception as e:
        print(f"[WARN] Graphify 工具初始化失败: {e}")

    # Houyi 数据库验证工具
    try:
        from tools.houyi_tool import create_houyi_tool
        default_cluster = os.getenv("HOUYI_DEFAULT_CLUSTER", "MES")
        tools["houyi"] = create_houyi_tool(default_cluster=default_cluster)
    except Exception as e:
        print(f"[WARN] Houyi 工具初始化失败: {e}")

    # Serena 代码分析工具
    try:
        from tools.serena_tool import create_serena_tool
        serena_path = os.getenv("SERENA_PROJECT_PATH")
        tools["serena"] = create_serena_tool(project_path=serena_path)
    except Exception as e:
        print(f"[WARN] Serena 工具初始化失败: {e}")

    return tools


working_memory = WorkingMemory()
short_term_memory = ShortTermMemory(redis_url=os.getenv("REDIS_URL", "redis://localhost:6379/0"))
long_term_memory = LongTermMemory(index_path=os.getenv("FAISS_INDEX_PATH", "./vector_store/faiss_index"))
mcp_server = create_default_tools(create_logistics_tools(MCPToolServer()))
metrics = AgentMetrics()
graph = None
mcp_client: MCPClient | None = None
troubleshooting_tools: dict[str, Any] = {}
ws_service: WeChatWebSocketService | None = None


async def _connect_external_mcp() -> dict[str, Any] | None:
    """
    尝试连接外部MCP服务器（ls-wb-logistics）。

    Returns:
        物流工具函数字典，连接失败返回None
    """
    global mcp_client

    mcp_command = os.getenv("LS_WB_MCP_COMMAND", "ls-wb-mcp")
    mcp_env = {}

    jwt_token = os.getenv("LS_WB_JWT_TOKEN")
    if jwt_token:
        mcp_env["LS_WB_JWT_TOKEN"] = jwt_token

    try:
        mcp_client = MCPClient(command=mcp_command, env=mcp_env)
        await mcp_client.connect()

        await register_external_tools(mcp_server, mcp_client)

        tools = {}

        for tool_info in mcp_client.list_tools():
            tool_name = tool_info["name"]
            tools[tool_name] = _make_tool_wrapper(tool_name)

        return tools
    except Exception as e:
        print(f"[WARN] 连接ls-wb-logistics MCP服务器失败: {e}")
        print("[INFO] 物流查询将使用存根数据")

        # Fallback: 使用 mcp_server 中注册的存根工具
        tools = {}
        for tool in mcp_server.list_tools():
            if tool["category"] == "logistics":
                tool_name = tool["name"]
                tools[tool_name] = _make_mcp_server_tool_wrapper(tool_name)

        return tools


def _make_mcp_server_tool_wrapper(tool_name: str):
    """创建 mcp_server 存根工具的包装函数"""
    async def wrapper(**kwargs) -> Any:
        result = await mcp_server.call_tool(tool_name, kwargs)
        if not result.success:
            raise RuntimeError(result.error)
        return result.result
    return wrapper


async def _call_mcp_tool(name: str, kwargs: dict) -> Any:
    """调用外部MCP工具的辅助函数"""
    if mcp_client is None:
        raise RuntimeError("MCP客户端未连接")
    result = await mcp_client.call_tool_safe(name, kwargs)
    if not result["success"]:
        raise RuntimeError(result["error"])
    return result["result"]


def _make_tool_wrapper(tool_name: str):
    """创建工具调用包装函数"""
    async def wrapper(**kwargs) -> Any:
        result = await _call_mcp_tool(tool_name, kwargs)
        # MCP 工具返回格式: {success: bool, error: str, message: str, data: dict}
        # 如果工具内部报告失败，抛出异常
        if isinstance(result, dict) and result.get("success") is False:
            error_msg = result.get("message") or result.get("error") or "Unknown error"
            raise RuntimeError(error_msg)
        return result
    return wrapper


async def _start_websocket_service() -> WeChatWebSocketService | None:
    """
    启动WebSocket长连接服务

    Returns:
        WebSocket服务实例，配置不完整时返回None
    """
    import os

    config_status = wechat_ws_config_status()

    if config_status["missing"]:
        print("[WARN] WebSocket配置不完整，未启动长连接服务")
        print(f"[INFO] 请配置 {', '.join(config_status['missing'])} 环境变量")
        return None

    # 创建WebSocket服务
    ws = WeChatWebSocketService()

    # 设置消息回调
    from tasks.wechat_stream_processor import create_stream_processor
    processor = create_stream_processor(ws)

    ws.set_callbacks(
        on_event=processor.handle_event,
        on_user_message=processor.handle_user_message,
        on_approval=processor.handle_approval,
    )

    # 启动连接（后台任务）
    asyncio.create_task(ws.start())

    return ws


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    global graph, troubleshooting_tools, ws_service

    init_tracer(
        service_name=os.getenv("OTEL_SERVICE_NAME", "smart-cs-multi-agent"),
        otlp_endpoint=os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"),
    )

    mcp_tools = await _connect_external_mcp()

    # 初始化问题排查工具
    troubleshooting_tools = _init_troubleshooting_tools()
    print(f"[INFO] 问题排查工具已初始化: {list(troubleshooting_tools.keys())}")
    print(f"[DEBUG] troubleshooting_tools content: {troubleshooting_tools}")

    from agents.supervisor import create_supervisor_graph

    graph = create_supervisor_graph(
        working_memory=working_memory,
        short_term_memory=short_term_memory,
        long_term_memory=long_term_memory,
        mcp_tools=mcp_tools,
        troubleshooting_tools=troubleshooting_tools,
    )

    long_term_memory.add_document(
        content="我们的理财产品A年化收益率为3.5%-5.2%，投资期限为6个月至3年，最低投资金额10000元。注意：理财非存款，产品有风险，投资须谨慎。",
        source="product_faq.md",
    )
    long_term_memory.add_document(
        content="退款政策：用户在购买后7天内可申请无理由退款，超过7天需提供合理原因。退款将在3-5个工作日内原路退回。",
        source="refund_policy.md",
    )
    long_term_memory.add_document(
        content="开户流程：1.准备身份证原件 2.填写开户申请表 3.进行视频认证 4.设置交易密码 5.完成风险评估问卷。整个流程约需15-30分钟。",
        source="account_guide.md",
    )

    # 启动WebSocket长连接服务（如果配置为websocket模式）
    connection_mode = os.getenv("WECHAT_CONNECTION_MODE", "http")
    if connection_mode == "websocket":
        ws_service = await _start_websocket_service()
        if ws_service:
            print("[INFO] WebSocket长连接服务已启动")

    yield

    # 清理资源
    if ws_service:
        await ws_service.stop()
        print("[INFO] WebSocket服务已关闭")

    if mcp_client:
        await mcp_client.disconnect()


app = FastAPI(
    title="智能客服多Agent系统",
    description="基于LangGraph的Supervisor编排多Agent智能客服系统",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(wechat_router)
app.include_router(support_router)


class ChatRequest(BaseModel):
    message: str
    user_id: str = "anonymous"
    session_id: str | None = None
    source: str = "api"
    chat_type: str = "private"
    user_role: str = ""
    wechat_chat_id: str | None = None


class ChatResponse(BaseModel):
    response: str
    session_id: str
    intent: str
    compliance_passed: bool


@app.post("/api/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    """主聊天接口"""
    if graph is None:
        raise HTTPException(status_code=503, detail="系统初始化中")

    session_id = request.session_id or str(uuid.uuid4())

    await short_term_memory.add_message(session_id, "user", request.message)

    from langchain_core.messages import HumanMessage

    initial_state = {
        "messages": [HumanMessage(content=request.message)],
        "user_id": request.user_id,
        "session_id": session_id,
        "intent": "",
        "sub_results": {},
        "compliance_passed": True,
        "final_response": "",
        "current_agent": "",
        "retry_count": 0,
    }

    config = {"configurable": {"thread_id": session_id}}

    try:
        result = await graph.ainvoke(initial_state, config=config)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"处理失败: {str(e)}")

    final_response = result.get("final_response", "系统处理异常，请稍后重试")

    await short_term_memory.add_message(session_id, "assistant", final_response)

    return ChatResponse(
        response=final_response,
        session_id=session_id,
        intent=result.get("intent", "unknown"),
        compliance_passed=result.get("compliance_passed", True),
    )


@app.get("/api/history/{session_id}")
async def get_history(session_id: str):
    """获取对话历史"""
    history = await short_term_memory.get_history(session_id)
    return {"session_id": session_id, "messages": history}


@app.get("/api/tools")
async def list_tools():
    """MCP工具发现接口"""
    return {"tools": mcp_server.list_tools()}


@app.post("/api/tools/call")
async def call_tool(request: dict):
    """MCP工具调用接口"""
    result = await mcp_server.call_tool(
        name=request.get("name", ""),
        arguments=request.get("arguments", {}),
    )
    return {
        "success": result.success,
        "result": result.result,
        "error": result.error,
        "duration_ms": result.duration_ms,
    }


@app.get("/api/metrics")
async def get_metrics():
    """获取系统指标"""
    return {
        "agent_metrics": metrics.get_summary(),
        "tool_call_log": mcp_server.get_call_log(last_n=20),
    }


@app.get("/health")
async def health_check():
    return {"status": "healthy", "version": "1.0.0"}


@app.get("/api/wechat/ws/status")
async def get_wechat_ws_status():
    """获取WebSocket长连接状态"""
    config_status = wechat_ws_config_status()
    if ws_service is None:
        message = "WebSocket服务未启用，请设置 WECHAT_CONNECTION_MODE=websocket"
        if config_status["mode"] == "websocket" and config_status["missing"]:
            message = "WebSocket配置不完整，未启动长连接服务"
        return {
            "enabled": False,
            "message": message,
            **config_status,
        }

    status = ws_service.get_status()
    return {
        "enabled": True,
        "mode": "websocket",
        **config_status,
        "state": status.state.value,
        "connected_at": status.connected_at,
        "last_heartbeat_at": status.last_heartbeat_at,
        "last_message_at": status.last_message_at,
        "message_count": status.message_count,
        "reconnect_count": status.reconnect_count,
        "error_count": status.error_count,
        "error_message": status.error_message,
    }


@app.get("/api/wechat/ws/logs")
async def get_wechat_ws_logs(last_n: int = 50):
    """获取WebSocket消息日志"""
    if ws_service is None:
        return {"enabled": False, "logs": []}

    logs = ws_service.get_message_log(last_n=last_n)
    return {
        "enabled": True,
        "total": len(logs),
        "logs": logs,
    }


# 静态文件挂载（测试界面）
import os as _os
_static_dir = _os.path.join(_os.path.dirname(__file__), "..", "static")
if _os.path.exists(_static_dir):
    app.mount("/", StaticFiles(directory=_static_dir, html=True), name="static")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "api.main:app",
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "8000")),
        reload=True,
    )






