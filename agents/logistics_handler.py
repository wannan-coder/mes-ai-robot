"""
物流查询Agent — 运单/快递信息查询
负责处理用户物流相关请求，调用ls-wb-logistics MCP工具获取运单信息。
支持通过工单ID或处方订单ID查询物流轨迹。
"""

from __future__ import annotations

import json
import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.language_models import BaseChatModel

from tracing.otel_config import trace_agent_call


LOGISTICS_SYSTEM_PROMPT = """你是一个专业的物流查询Agent，负责帮助用户查询快递物流信息。

你的职责：
1. 分析用户需求，提取查询关键信息（工单ID、订单号等）
2. 确定查询类型（工单ID查询快递详情 vs 订单号查询运单）
3. 调用物流查询工具获取信息
4. 格式化输出物流轨迹

支持的查询方式：
- 工单ID查询：获取快递公司、运单号、物流轨迹
- 处方订单ID查询：获取关联的运单信息

运单类型说明：
- hj: 活性运单（常规药品配送）
- gj: 硅胶运单（特殊材质配送）
- yx: 隐形运单（隐形眼镜配送）

请以JSON格式返回解析结果：
{
    "action": "express_detail|waybill_by_order|list_types",
    "work_order_id": 工单ID(整数),
    "pres_order_id": 处方订单ID(整数),
    "waybill_type": "hj|gj|yx"
}

只返回JSON，不要其他内容。
"""


class LogisticsHandlerAgent:
    """物流查询Agent"""

    def __init__(
        self,
        llm: BaseChatModel,
        mcp_tools: dict[str, Any] | None = None,
    ):
        """
        初始化物流查询Agent。

        Args:
            llm: 语言模型实例
            mcp_tools: MCP工具函数字典，包含物流查询工具
        """
        self.llm = llm
        self.mcp_tools = mcp_tools or {}

    @trace_agent_call("logistics_extract_entities")
    async def extract_entities(self, user_message: str) -> dict:
        """从用户消息中提取查询实体信息"""
        messages = [
            SystemMessage(content=LOGISTICS_SYSTEM_PROMPT),
            HumanMessage(content=f"用户消息: {user_message}"),
        ]

        response = await self.llm.ainvoke(messages)

        try:
            result = json.loads(response.content)
            return result
        except json.JSONDecodeError:
            result = {"action": "unknown"}
            # 支持多种ID格式：纯数字、字母开头、数字字母组合
            # 匹配 "工单号"、"工单"、"工单物流" 等各种形式，冒号可选
            id_patterns = [
                (r"工单(?:号|物流)?[：:]?\s*([A-Za-z0-9][-_A-Za-z0-9]*)", "work_order_id"),
                (r"订单(?:号)?[：:]?\s*([A-Za-z0-9][-_A-Za-z0-9]*)", "pres_order_id"),
                (r"(?:WO|wo)[-_]?([A-Za-z0-9]+)", "work_order_id"),
                (r"(?:ORD|ord)[-_]?([A-Za-z0-9]+)", "pres_order_id"),
            ]
            for pattern, key in id_patterns:
                match = re.search(pattern, user_message, re.IGNORECASE)
                if match:
                    id_value = match.group(1) if match.lastindex else match.group()
                    # 保留原始ID值（字符串形式），同时提取数字部分
                    result[key] = id_value
                    result["action"] = key == "work_order_id" and "express_detail" or "waybill_by_order"
                    break

            return result

    @trace_agent_call("logistics_query_express")
    async def query_express_detail(self, work_order_id: int | str) -> str:
        """查询快递物流详情"""
        tool = self.mcp_tools.get("query_express_detail")
        if tool is None:
            return f"物流查询工具暂未连接。工单ID: {work_order_id}"

        try:
            if callable(tool):
                # 尝试转换为整数（兼容旧接口），失败则使用字符串
                try:
                    numeric_id = int(work_order_id) if isinstance(work_order_id, str) else work_order_id
                    data = await tool(work_order_id=numeric_id)
                except ValueError:
                    # 工单ID包含字母，无法转换为整数
                    return (
                        f"抱歉，工单ID '{work_order_id}' 格式不被物流系统支持。\n"
                        f"当前物流查询系统仅支持纯数字格式的工单ID。\n"
                        f"请提供正确的工单ID（如：202503260023406），或联系客服获取帮助。"
                    )
            else:
                return f"物流查询工具配置错误。"

            return self._format_express_result(data, work_order_id)
        except Exception as e:
            error_msg = str(e)
            # 处理外部服务验证错误
            if "int_parsing" in error_msg or "valid integer" in error_msg:
                return (
                    f"抱歉，工单ID '{work_order_id}' 格式不被物流系统支持。\n"
                    f"当前物流查询系统仅支持纯数字格式的工单ID。\n"
                    f"请提供正确的工单ID（如：202503260023406），或联系客服获取帮助。"
                )
            # 处理认证错误 (包含认证相关关键词)
            if any(kw in error_msg.lower() for kw in ["token", "auth", "认证", "401"]):
                return f"物流查询失败 (工单ID: {work_order_id})\n错误: Token无效或已过期\n请稍后重试或联系客服。"
            # 其他 API 错误（如工单不存在等）
            return (
                f"物流查询失败 (工单ID: {work_order_id})\n"
                f"错误: {error_msg}\n"
                f"请确认工单ID是否正确，或联系客服获取帮助。"
            )

    @trace_agent_call("logistics_query_waybill")
    async def query_waybill_by_order(
        self,
        pres_order_id: int | str,
        waybill_type: str | None = None,
    ) -> str:
        """查询订单关联的运单信息"""
        tool = self.mcp_tools.get("query_waybill_by_order")
        if tool is None:
            return f"运单查询工具暂未连接。订单ID: {pres_order_id}"

        try:
            if callable(tool):
                # 尝试转换为整数（兼容旧接口），失败则使用字符串
                try:
                    numeric_id = int(pres_order_id) if isinstance(pres_order_id, str) else pres_order_id
                    data = await tool(
                        pres_order_id=numeric_id,
                        waybill_type=waybill_type,
                    )
                except ValueError:
                    # 订单ID包含字母，无法转换为整数，使用原始值
                    data = await tool(
                        pres_order_id=pres_order_id,
                        waybill_type=waybill_type,
                    )
            else:
                return f"运单查询工具配置错误。"

            return self._format_waybill_result(data, pres_order_id)
        except Exception as e:
            return f"运单查询失败: {str(e)}"

    @trace_agent_call("logistics_list_types")
    async def list_waybill_types(self) -> str:
        """获取运单类型列表"""
        tool = self.mcp_tools.get("list_waybill_types")
        if tool is None:
            return "运单类型查询工具暂未连接。"

        try:
            if callable(tool):
                data = await tool()
            else:
                return "运单类型查询工具配置错误。"

            types = data.get("waybill_types", [])
            return f"支持的运单类型：\n- hj: 活性运单（常规药品配送）\n- gj: 硅胶运单（特殊材质配送）\n- yx: 隐形运单（隐形眼镜配送）"
        except Exception as e:
            return f"运单类型查询失败: {str(e)}"

    def _format_express_result(self, data: dict, work_order_id: int | str) -> str:
        """格式化快递查询结果"""
        # 检查API返回的错误信息 (code != 0 表示错误)
        code = data.get("code")
        if code is not None and code != 0 and code != "0":
            error_msg = data.get("msg", "查询失败")
            # 特殊错误码处理
            if code == 410:
                return f"物流查询失败 (工单ID: {work_order_id})\n错误: 工单ID不存在或格式异常\n请确认工单ID是否正确，或联系客服获取帮助。"
            elif code == 401:
                return f"物流查询失败 (工单ID: {work_order_id})\n错误: Token无效或已过期\n请稍后重试或联系客服。"
            else:
                return f"物流查询失败 (工单ID: {work_order_id})\n错误: {error_msg}\n请稍后重试或联系客服。"

        lines = [f"📦 快递物流查询结果\n"]
        lines.append(f"工单ID: {work_order_id}")
        lines.append(f"快递公司: {data.get('express_company', '未知')}")
        lines.append(f"运单号: {data.get('waybill_code', '未知')}")
        lines.append(f"当前状态: {data.get('status', '未知')}")

        routes = data.get("routes", [])
        if routes:
            lines.append("\n📍 物流轨迹:")
            for route in routes:
                lines.append(f"  - {route.get('time', '')} | {route.get('location', '')} | {route.get('status', '')}")

        return "\n".join(lines)

    def _format_waybill_result(self, data: dict, pres_order_id: int | str) -> str:
        """格式化运单查询结果"""
        lines = [f"📦 运单信息查询结果\n"]
        lines.append(f"处方订单ID: {pres_order_id}")
        lines.append(f"运单ID: {data.get('waybill_id', '未知')}")
        lines.append(f"运单号: {data.get('waybill_code', '未知')}")
        lines.append(f"运单状态: {data.get('waybill_status', '未知')}")
        lines.append(f"运单类型: {data.get('waybill_type', '未知')}")

        return "\n".join(lines)

    @trace_agent_call("logistics_handler_process")
    async def process(self, state: dict[str, Any]) -> dict[str, Any]:
        """作为Graph节点处理状态"""
        messages = state.get("messages", [])
        if not messages:
            return state

        last_message = messages[-1].content

        entities = await self.extract_entities(last_message)
        action = entities.get("action", "unknown")

        if action == "express_detail" and entities.get("work_order_id"):
            result = await self.query_express_detail(entities["work_order_id"])
        elif action == "waybill_by_order" and entities.get("pres_order_id"):
            result = await self.query_waybill_by_order(
                entities["pres_order_id"],
                entities.get("waybill_type"),
            )
        elif action == "list_types":
            result = await self.list_waybill_types()
        else:
            result = (
                "抱歉，无法识别您的物流查询需求。\n"
                "您可以提供以下信息进行查询：\n"
                "- 工单ID（查询快递详情）\n"
                "- 订单号（查询运单信息）"
            )

        return {
            **state,
            "sub_results": {
                **state.get("sub_results", {}),
                "logistics_handler": result,
            },
        }