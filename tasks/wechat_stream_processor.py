"""
WebSocket长连接流式响应处理器
- 处理用户进入会话事件（发送欢迎语）
- 处理用户消息（调用Agent编排，流式推送响应）
- 处理审批回调
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from langchain_core.messages import HumanMessage

from models.wechat_ws_models import (
    WSEventCallback,
    WSEventType,
    WSMessageCallback,
    WSApprovalCallback,
    WSCallbackType,
)
from services.wechat_websocket import WeChatWebSocketService
from services.wechat_role_service import WeChatRoleService
from services.wechat_service import WeChatService
from config.wechat_config import WeChatConfig


class WeChatStreamProcessor:
    """WebSocket流式响应处理器"""

    def __init__(
        self,
        ws_service: WeChatWebSocketService,
        config: WeChatConfig | None = None,
    ):
        self.ws_service = ws_service
        self.config = config or WeChatConfig()
        self.role_service = WeChatRoleService(config)

        # 欢迎语模板
        self.welcome_messages = {
            "production": "您好！我是生产技术支持助手，可以帮助您查询生产进度、设备故障、工单状态等。请问有什么可以帮您？",
            "sales": "您好！我是销售支持助手，可以帮助您查询库存、订单信息、客户资料等。请问有什么可以帮您？",
            "customer_service": "您好！我是客服支持助手，可以帮助您查询工单、处理退款申请、物流追踪等。请问有什么可以帮您？",
            "other": "您好！我是智能客服助手，请问有什么可以帮您？",
        }

    async def handle_event(self, event: WSEventCallback) -> None:
        """
        处理用户进入/退出会话事件

        用户首次进入机器人单聊会话时触发，可发送欢迎语
        """
        if event.event_type == WSEventType.ENTER:
            # 用户进入会话，发送欢迎语
            user_id = event.user_id

            # 获取用户角色
            role_info = await self.role_service.get_user_role(user_id)
            role = role_info.role.value

            # 选择对应的欢迎语
            welcome_msg = self.welcome_messages.get(role, self.welcome_messages["other"])

            # 发送欢迎语
            await self.ws_service.send_welcome_message(user_id, welcome_msg)
            print(f"[INFO] 用户 {user_id} 进入会话，已发送欢迎语")

        elif event.event_type == WSEventType.EXIT:
            print(f"[INFO] 用户 {event.user_id} 退出会话")

    async def handle_user_message(self, message: WSMessageCallback) -> None:
        """
        处理用户发送的消息

        流程：
        1. 获取用户角色
        2. 调用Agent编排生成响应
        3. 流式推送响应
        """
        user_id = message.user_id
        content = message.content

        print(f"[INFO] 收到用户消息: user_id={user_id}, content={content}")

        try:
            # 1. 获取用户角色
            role_info = await self.role_service.get_user_role(user_id)

            # 2. 构建会话ID（按日期分组）
            from datetime import datetime
            session_id = f"wx_ws_{user_id}_{datetime.now().strftime('%Y%m%d')}"

            # 3. 调用Agent编排（延迟导入避免循环依赖）
            from agents.supervisor import graph, short_term_memory

            if graph is None:
                await self._send_error(user_id, "系统初始化中，请稍后重试")
                return

            # 4. 保存用户消息到短期记忆
            if short_term_memory:
                await short_term_memory.add_message(session_id, "user", content)

            # 5. 构建AgentState
            initial_state: dict[str, Any] = {
                "messages": [HumanMessage(content=content)],
                "user_id": f"wechat_{user_id}",
                "session_id": session_id,
                "intent": "",
                "sub_results": {},
                "compliance_passed": True,
                "final_response": "",
                "current_agent": "",
                "retry_count": 0,
                "source": "wechat_ws",
                "chat_type": message.chat_type,
                "user_role": role_info.role.value,
                "wechat_chat_id": message.chat_id,
            }

            # 6. 执行Agent编排
            config = {"configurable": {"thread_id": session_id}}
            result = await graph.ainvoke(initial_state, config=config)

            final_response = result.get("final_response", "系统处理异常，请稍后重试")

            # 7. 保存响应到短期记忆
            if short_term_memory:
                await short_term_memory.add_message(session_id, "assistant", final_response)

            # 8. 流式推送响应
            await self._send_stream_response(user_id, final_response)

            print(f"[INFO] 消息处理完成: user_id={user_id}")

        except Exception as e:
            error_msg = f"抱歉，系统处理异常: {str(e)}"
            await self._send_error(user_id, error_msg)
            print(f"[ERROR] 处理用户消息失败: {e}")

    async def handle_approval(self, approval: WSApprovalCallback) -> None:
        """
        处理审批回调

        审批通过/拒绝后执行对应操作
        """
        user_id = approval.user_id
        approval_id = approval.approval_id
        status = approval.approval_status
        reason = approval.approval_reason

        print(f"[INFO] 收到审批回调: approval_id={approval_id}, status={status}")

        if status == 1:  # 通过
            # 执行审批通过后的操作
            original_request = approval.original_request
            action = original_request.get("action", "")

            if action:
                # 根据action执行对应操作（如修改订单、创建退款等）
                # 这里需要根据实际业务实现
                await self.ws_service.send_complete_response(
                    user_id=user_id,
                    content=f"审批已通过，正在执行操作: {action}",
                )
            else:
                await self.ws_service.send_complete_response(
                    user_id=user_id,
                    content=f"审批已通过",
                )

        elif status == 2:  # 拒绝
            await self.ws_service.send_complete_response(
                user_id=user_id,
                content=f"审批已拒绝，原因: {reason or '未提供'}",
            )

    async def _send_stream_response(self, user_id: str, content: str) -> None:
        """
        流式推送响应

        将响应内容分段推送，支持长文本分段显示
        """
        # 简单分段策略：按句子分割
        segments = self._split_content(content)

        seq = 1
        for i, segment in enumerate(segments):
            is_last = i == len(segments) - 1

            success = await self.ws_service.send_stream_chunk(
                user_id=user_id,
                content=segment,
                seq=seq,
                finish=is_last,
            )

            if not success:
                print(f"[ERROR] 流式推送失败: seq={seq}")
                # 推送失败，尝试一次性发送完整内容
                await self.ws_service.send_complete_response(user_id, content)
                return

            seq += 1

            # 短暂延迟，让用户看到分段效果
            await asyncio.sleep(0.05)

    def _split_content(self, content: str) -> list[str]:
        """
        将内容分段

        分段策略：
        1. 短文本（<100字符）不分段
        2. 长文本按换行符或句子分割
        3. 每段不超过200字符
        """
        if len(content) < 100:
            return [content]

        segments = []

        # 先按换行符分割
        lines = content.split("\n")

        for line in lines:
            if len(line) <= 200:
                segments.append(line)
            else:
                # 长行按句子分割
                sentences = re.split(r'[。！？；]', line)
                for sentence in sentences:
                    if sentence:
                        segments.append(sentence)

        # 合并太短的片段
        merged = []
        current = ""

        for seg in segments:
            if len(current) + len(seg) < 100:
                current += seg
            else:
                if current:
                    merged.append(current)
                current = seg

        if current:
            merged.append(current)

        return merged if merged else [content]

    async def _send_error(self, user_id: str, error: str) -> None:
        """发送错误消息"""
        await self.ws_service.send_complete_response(user_id, error)


# ============================================================
# 全局处理器实例
# ============================================================

_stream_processor: WeChatStreamProcessor | None = None


def get_stream_processor(ws_service: WeChatWebSocketService) -> WeChatStreamProcessor:
    """获取流式处理器实例"""
    global _stream_processor
    if _stream_processor is None:
        _stream_processor = WeChatStreamProcessor(ws_service)
    return _stream_processor


def create_stream_processor(ws_service: WeChatWebSocketService) -> WeChatStreamProcessor:
    """创建新的流式处理器实例"""
    return WeChatStreamProcessor(ws_service)