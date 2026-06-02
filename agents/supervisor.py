"""
Supervisor编排Agent — 中央协调者
负责接收用户请求，根据意图路由到对应子Agent，汇总结果返回。
采用LangGraph StateGraph实现，支持并行调度和Human-in-the-Loop断点。
"""

from __future__ import annotations

import json
import operator
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_anthropic import ChatAnthropic
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages
from langgraph.checkpoint.memory import MemorySaver

from agents.intent_router import IntentRouterAgent
from agents.knowledge_rag import KnowledgeRAGAgent
from agents.ticket_handler import TicketHandlerAgent
from agents.compliance_checker import ComplianceCheckerAgent
from agents.logistics_handler import LogisticsHandlerAgent
from agents.online_issue_troubleshooting import OnlineIssueTroubleshootingAgent
from memory.working_memory import WorkingMemory
from memory.short_term import ShortTermMemory
from memory.long_term import LongTermMemory
from tracing.otel_config import trace_agent_call


# ─── 状态定义 ───

class AgentState(TypedDict):
    """Supervisor编排的全局状态"""
    messages: Annotated[list[BaseMessage], add_messages]
    user_id: str
    session_id: str
    intent: str
    sub_results: dict[str, Any]
    compliance_passed: bool
    final_response: str
    current_agent: str
    retry_count: int
    # 企微渠道扩展字段
    source: str
    chat_type: str
    user_role: str
    wechat_chat_id: str


# ─── Supervisor节点 ───

SUPERVISOR_SYSTEM_PROMPT = """你是一个智能客服系统的Supervisor（主管编排Agent）。
你的职责是：
1. 分析用户意图，决定分发给哪个子Agent处理
2. 汇总子Agent的处理结果，生成最终回复
3. 确保所有回复都经过合规审查

可用的子Agent：
- knowledge_rag: 知识库检索和回答（产品咨询、政策了解、利率查询）
- ticket_handler: 工单创建和查询（退款申请、理赔申请、开户申请、投诉）
- compliance_checker: 合规审查和敏感词检测（资金安全、账户异常、欺诈举报）
- logistics_handler: 物流查询（快递轨迹、运单状态、配送进度、包裹查询）

路由规则示例：
- "理财产品A收益率是多少" → knowledge_rag
- "我要申请退款" → ticket_handler
- "我的快递到哪了" → logistics_handler
- "查询工单12345的物流状态" → logistics_handler
- "运单号SF123456包裹追踪" → logistics_handler
- "账户被盗了" → compliance_checker

根据用户消息，决定下一步路由到哪个Agent。
"""


class SupervisorNode:
    """Supervisor决策节点"""

    def __init__(self, llm: ChatAnthropic, working_memory: WorkingMemory):
        self.llm = llm
        self.working_memory = working_memory

    @trace_agent_call("supervisor")
    async def route_decision(self, state: AgentState) -> AgentState:
        """分析用户意图，决定路由"""
        messages = state["messages"]
        session_id = state.get("session_id", "default")

        context = self.working_memory.get_context(session_id)

        # Extract the last user message explicitly
        last_user_message = ""
        for msg in reversed(messages):
            if hasattr(msg, "content") and msg.__class__.__name__ == "HumanMessage":
                last_user_message = msg.content
                break

        routing_prompt = [
            SystemMessage(content=SUPERVISOR_SYSTEM_PROMPT),
            HumanMessage(content=f"""用户消息: {last_user_message}

请分析上述用户消息，返回应该路由到的Agent名称。
只返回以下之一: knowledge_rag, ticket_handler, compliance_checker, logistics_handler, online_issue_troubleshooting
不要返回其他任何内容，只返回Agent名称。"""),
            HumanMessage(content=(
                "Additional valid route: online_issue_troubleshooting. "
                "Use it for production issues, online errors, timeouts, abnormal status, "
                "data inconsistency, logs, traceId/requestId, API paths, orderId, "
                "patientId, taskId, or read-only SQL investigation."
            )),
        ]

        response = await self.llm.ainvoke(routing_prompt)
        intent = response.content.strip().lower()

        # Clean up common variations
        intent = intent.replace(".", "").replace("。", "").strip()
        if "logistics" in intent or "logistics_handler" in intent:
            intent = "logistics_handler"
        elif "online_issue" in intent or "troubleshooting" in intent:
            intent = "online_issue_troubleshooting"
        elif "ticket" in intent or "ticket_handler" in intent:
            intent = "ticket_handler"
        elif "compliance" in intent or "compliance_checker" in intent:
            intent = "compliance_checker"
        else:
            intent = "knowledge_rag"

        valid_intents = {
            "knowledge_rag",
            "ticket_handler",
            "compliance_checker",
            "logistics_handler",
            "online_issue_troubleshooting",
        }
        if intent not in valid_intents:
            intent = "knowledge_rag"

        self.working_memory.update(session_id, {"last_intent": intent})

        return {
            **state,
            "intent": intent,
            "current_agent": "supervisor",
        }

    @trace_agent_call("supervisor_synthesize")
    async def synthesize_response(self, state: AgentState) -> AgentState:
        """汇总子Agent结果，生成最终回复"""
        sub_results = state.get("sub_results", {})
        compliance_passed = state.get("compliance_passed", True)

        if not compliance_passed:
            final_response = (
                "抱歉，您的请求涉及敏感内容，已转交人工客服处理。"
                "工单编号已自动生成，请留意后续通知。"
            )
        else:
            result_parts = []
            for agent_name, result in sub_results.items():
                if agent_name == "compliance":
                    continue
                if result:
                    if isinstance(result, str):
                        result_parts.append(result)
                    elif isinstance(result, dict):
                        result_parts.append(json.dumps(result, ensure_ascii=False))
                    else:
                        result_parts.append(str(result))
            final_response = "\n\n".join(result_parts) if result_parts else "抱歉，暂时无法处理您的请求，请稍后重试。"

        return {
            **state,
            "final_response": final_response,
            "messages": [AIMessage(content=final_response)],
        }


# ─── 路由函数 ───

def route_to_agent(state: AgentState) -> str:
    """根据意图路由到对应Agent节点"""
    intent = state.get("intent", "knowledge_rag")
    route_map = {
        "knowledge_rag": "knowledge_rag",
        "ticket_handler": "ticket_handler",
        "compliance_checker": "compliance_check",
        "logistics_handler": "logistics_handler",
        "online_issue_troubleshooting": "online_issue_troubleshooting",
    }
    return route_map.get(intent, "knowledge_rag")


def should_check_compliance(state: AgentState) -> str:
    """所有回复都需经过合规审查"""
    return "compliance_check"


# ─── 构建Graph ───

def create_supervisor_graph(
    llm: ChatAnthropic | None = None,
    working_memory: WorkingMemory | None = None,
    short_term_memory: ShortTermMemory | None = None,
    long_term_memory: LongTermMemory | None = None,
    mcp_tools: dict[str, Any] | None = None,
    troubleshooting_tools: dict[str, Any] | None = None,
    enable_checkpointing: bool = True,
) -> StateGraph:
    """
    构建Supervisor编排的多Agent StateGraph。

    这是整个系统的核心入口，将多个子Agent通过有向图连接起来，
    由Supervisor节点负责路由决策和结果汇总。

    Args:
        llm: 语言模型实例
        working_memory: 工作记忆
        short_term_memory: 短期记忆
        long_term_memory: 长期记忆
        mcp_tools: MCP工具函数字典（用于物流查询等外部工具）
        troubleshooting_tools: 问题排查工具字典（Graphify, Serena, Houyi）
        enable_checkpointing: 是否启用检查点（支持断点恢复）
    """
    if llm is None:
        import os
        model_name = os.getenv("MODEL_NAME", "glm-5")
        base_url = os.getenv("ANTHROPIC_BASE_URL")
        llm = ChatAnthropic(model=model_name, anthropic_api_url=base_url, temperature=0)
    if working_memory is None:
        working_memory = WorkingMemory()

    supervisor = SupervisorNode(llm, working_memory)

    intent_router = IntentRouterAgent(llm)
    knowledge_agent = KnowledgeRAGAgent(llm, long_term_memory)
    ticket_agent = TicketHandlerAgent(llm)
    compliance_agent = ComplianceCheckerAgent(llm)
    logistics_agent = LogisticsHandlerAgent(llm, mcp_tools=mcp_tools)
    troubleshooting_agent = OnlineIssueTroubleshootingAgent(llm, tools=troubleshooting_tools)

    graph = StateGraph(AgentState)

    graph.add_node("supervisor_route", supervisor.route_decision)
    graph.add_node("knowledge_rag", knowledge_agent.process)
    graph.add_node("ticket_handler", ticket_agent.process)
    graph.add_node("compliance_check", compliance_agent.process)
    graph.add_node("logistics_handler", logistics_agent.process)
    graph.add_node("online_issue_troubleshooting", troubleshooting_agent.process)
    graph.add_node("synthesize", supervisor.synthesize_response)

    graph.set_entry_point("supervisor_route")

    graph.add_conditional_edges(
        "supervisor_route",
        route_to_agent,
        {
            "knowledge_rag": "knowledge_rag",
            "ticket_handler": "ticket_handler",
            "compliance_check": "compliance_check",
            "logistics_handler": "logistics_handler",
            "online_issue_troubleshooting": "online_issue_troubleshooting",
        },
    )

    graph.add_edge("knowledge_rag", "compliance_check")
    graph.add_edge("ticket_handler", "compliance_check")
    graph.add_edge("logistics_handler", "compliance_check")
    graph.add_edge("online_issue_troubleshooting", "compliance_check")
    graph.add_edge("compliance_check", "synthesize")
    graph.add_edge("synthesize", END)

    checkpointer = MemorySaver() if enable_checkpointing else None
    compiled = graph.compile(checkpointer=checkpointer)

    return compiled
