"""
企业微信异步消息处理器
后台任务执行：角色识别 → Agent处理 → 发送响应
"""

from __future__ import annotations

import asyncio
import os
from typing import Any

from langchain_core.messages import HumanMessage

from adapters.wechat_adapter import WeChatAdapter
from services.wechat_service import WeChatService
from services.wechat_role_service import WeChatRoleService
from config.wechat_config import WeChatConfig
from models.wechat_models import WeChatMessage


class WeChatProcessor:
    """企微消息异步处理器"""

    def __init__(self, config: WeChatConfig | None = None):
        self.config = config or WeChatConfig()
        self.adapter = WeChatAdapter(self.config)
        self.wechat_service = WeChatService(self.config)
        self.role_service = WeChatRoleService(self.config, self.wechat_service)

    def process_async(self, message: WeChatMessage) -> None:
        """启动后台异步处理（不阻塞回调响应）"""
        asyncio.create_task(self._process_message(message))

    async def _process_message(self, message: WeChatMessage) -> None:
        """实际处理逻辑"""
        try:
            # 1. 获取用户角色
            role_info = await self.role_service.get_user_role(message.from_user_id)

            # 2. 构建ChatRequest
            chat_request = self.adapter.convert_to_chat_request(message, role_info)

            # 3. 获取全局graph实例（延迟导入避免循环依赖）
            from agents.supervisor import graph, short_term_memory

            if graph is None:
                await self._send_error_response(message, "系统初始化中")
                return

            # 4. 保存用户消息到短期记忆
            if short_term_memory:
                await short_term_memory.add_message(
                    chat_request["session_id"],
                    "user",
                    message.content,
                )

            # 5. 构建AgentState
            initial_state: dict[str, Any] = {
                "messages": [HumanMessage(content=message.content)],
                "user_id": chat_request["user_id"],
                "session_id": chat_request["session_id"],
                "intent": "",
                "sub_results": {},
                "compliance_passed": True,
                "final_response": "",
                "current_agent": "",
                "retry_count": 0,
                # 企微扩展字段
                "source": chat_request.get("source", "api"),
                "chat_type": chat_request.get("chat_type", "private"),
                "user_role": chat_request.get("user_role", "other"),
                "wechat_chat_id": chat_request.get("wechat_chat_id"),
            }

            # 6. 执行Agent编排
            config = {"configurable": {"thread_id": chat_request["session_id"]}}
            result = await graph.ainvoke(initial_state, config=config)

            final_response = result.get("final_response", "系统处理异常，请稍后重试")

            # 7. 保存响应到短期记忆
            if short_term_memory:
                await short_term_memory.add_message(
                    chat_request["session_id"],
                    "assistant",
                    final_response,
                )

            # 8. 发送响应到企微
            await self._send_response(message, final_response)

        except Exception as e:
            error_msg = f"抱歉，系统处理异常: {str(e)}"
            await self._send_error_response(message, error_msg)

    async def _send_response(self, original_msg: WeChatMessage, response: str) -> None:
        """发送响应到企微"""
        try:
            await self.wechat_service.send_message(
                user_id=original_msg.from_user_id,
                message=response,
                chat_id=original_msg.chat_id,
            )
        except Exception as e:
            print(f"[ERROR] 发送企微消息失败: {e}")

    async def _send_error_response(self, original_msg: WeChatMessage, error: str) -> None:
        """发送错误响应"""
        try:
            await self.wechat_service.send_message(
                user_id=original_msg.from_user_id,
                message=error,
                chat_id=original_msg.chat_id,
            )
        except Exception as e:
            print(f"[ERROR] 发送错误响应失败: {e}")


# 全局处理器实例
_processor: WeChatProcessor | None = None


def get_processor() -> WeChatProcessor:
    """获取全局处理器实例"""
    global _processor
    if _processor is None:
        _processor = WeChatProcessor()
    return _processor
