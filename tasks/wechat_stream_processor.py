"""
WebSocket长连接流式响应处理器
- 处理用户进入会话事件（发送欢迎语）
- 处理用户消息（调用Agent编排，流式推送响应）
- 处理审批回调
"""

from __future__ import annotations

import asyncio
import os
import re
from datetime import datetime
from typing import Any, Callable

from models.support_diagnosis_models import DiagnosisResponse, SupportDiagnosisOptions, SupportDiagnosisRequest
from models.wechat_ws_models import (
    WSEventCallback,
    WSEventType,
    WSMessageCallback,
    WSApprovalCallback,
)
from services.diagnosis_runtime_graph import DiagnosisRuntimeGraph
from services.wechat_output_formatter import WeChatOutputFormatter
from services.wechat_websocket import WeChatWebSocketService
from services.wechat_role_service import WeChatRoleService
from config.wechat_config import WeChatConfig


class WeChatStreamProcessor:
    """WebSocket流式响应处理器"""

    def __init__(
        self,
        ws_service: WeChatWebSocketService,
        config: WeChatConfig | None = None,
        role_service: WeChatRoleService | None = None,
        diagnosis_runtime_factory: Callable[[], DiagnosisRuntimeGraph] | None = None,
        formatter: WeChatOutputFormatter | None = None,
        agent_entry: str | None = None,
    ):
        self.ws_service = ws_service
        self.config = config or WeChatConfig()
        self.role_service = role_service or WeChatRoleService(config)
        self.diagnosis_runtime_factory = diagnosis_runtime_factory or DiagnosisRuntimeGraph
        self.formatter = formatter or WeChatOutputFormatter.from_env()
        self.agent_entry = (agent_entry or os.getenv("WECHAT_AGENT_ENTRY", "support_diagnosis")).strip().lower()
        self.group_mention_only = os.getenv("WECHAT_GROUP_MENTION_ONLY", "true").lower() in {"1", "true", "yes", "on"}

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
            await self.ws_service.send_welcome_message(event.req_id, welcome_msg)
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
            if not self._should_process_message(message):
                print(f"[INFO] 群聊消息未@机器人，忽略: user_id={user_id}, chat_id={message.chat_id}")
                return

            role_info = await self.role_service.get_user_role(user_id)

            session_id = f"wx_ws_{user_id}_{datetime.now().strftime('%Y%m%d')}"

            if self.agent_entry == "supervisor":
                await self._handle_supervisor_message(message, role_info.role.value, session_id)
            else:
                await self._handle_support_diagnosis_message(message)

            print(f"[INFO] 消息处理完成: user_id={user_id}")

        except Exception as e:
            error_msg = f"抱歉，系统处理异常: {str(e)}"
            await self._send_error(message, error_msg)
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
                    req_id=approval.req_id,
                    stream_id=approval.msg_id or approval.req_id,
                    content=f"审批已通过，正在执行操作: {action}",
                )
            else:
                await self.ws_service.send_complete_response(
                    req_id=approval.req_id,
                    stream_id=approval.msg_id or approval.req_id,
                    content=f"审批已通过",
                )

        elif status == 2:  # 拒绝
            await self.ws_service.send_complete_response(
                req_id=approval.req_id,
                stream_id=approval.msg_id or approval.req_id,
                content=f"审批已拒绝，原因: {reason or '未提供'}",
            )

    async def _handle_support_diagnosis_message(self, message: WSMessageCallback) -> None:
        request = SupportDiagnosisRequest(
            message=message.content,
            source="wechat_ws",
            attachments=[],
            options=SupportDiagnosisOptions(
                allow_sql=self._env_bool("WECHAT_SUPPORT_ALLOW_SQL", True),
                allow_log_search=self._env_bool("WECHAT_SUPPORT_ALLOW_LOG_SEARCH", True),
                allow_deep_investigation=self._env_bool("WECHAT_SUPPORT_ALLOW_DEEP_INVESTIGATION", False),
            ),
        )

        runtime = self.diagnosis_runtime_factory()
        final_response: DiagnosisResponse | None = None
        seq = 1
        progress_count = 0
        progress_lines: list[str] = []
        stream_id = self._stream_id(message)
        async for event in runtime.run_stream(request):
            if event.event == "final":
                final_response = DiagnosisResponse.model_validate(event.data)
                continue
            progress = self.formatter.format_progress(event)
            if progress and progress_count < 4:
                progress_lines.append(progress)
                success = await self.ws_service.send_stream_chunk(
                    req_id=message.req_id,
                    stream_id=stream_id,
                    content=self._progress_block(progress_lines),
                    seq=seq,
                    finish=False,
                )
                if success:
                    seq += 1
                    progress_count += 1

        if final_response is None:
            raise RuntimeError("诊断链路未返回最终结果")

        if progress_lines:
            await self.ws_service.send_stream_chunk(
                req_id=message.req_id,
                stream_id=stream_id,
                content=self._progress_block([*progress_lines, "诊断完成，正在发送完整报告..."]),
                seq=seq,
                finish=True,
            )

        await self._send_markdown_report(message, final_response)

    async def _handle_supervisor_message(self, message: WSMessageCallback, role: str, session_id: str) -> None:
        from langchain_core.messages import HumanMessage
        from api import main as main_app

        graph = getattr(main_app, "graph", None)
        short_term_memory = getattr(main_app, "short_term_memory", None)
        if graph is None:
            await self._send_error(message, "系统初始化中，请稍后重试")
            return

        if short_term_memory:
            await short_term_memory.add_message(session_id, "user", message.content)

        initial_state: dict[str, Any] = {
            "messages": [HumanMessage(content=message.content)],
            "user_id": f"wechat_{message.user_id}",
            "session_id": session_id,
            "intent": "",
            "sub_results": {},
            "compliance_passed": True,
            "final_response": "",
            "current_agent": "",
            "retry_count": 0,
            "source": "wechat_ws",
            "chat_type": message.chat_type,
            "user_role": role,
            "wechat_chat_id": message.chat_id,
        }
        result = await graph.ainvoke(initial_state, config={"configurable": {"thread_id": session_id}})
        final_response = result.get("final_response", "系统处理异常，请稍后重试")
        if short_term_memory:
            await short_term_memory.add_message(session_id, "assistant", final_response)
        await self._send_stream_response(message, final_response)

    def _should_process_message(self, message: WSMessageCallback) -> bool:
        if message.chat_type != "group" or not self.group_mention_only:
            return True
        mentions = {value for value in message.mentioned_list if value}
        if not mentions:
            return False
        bot_candidates = {
            value for value in (
                self.config.BOT_USER_ID,
                os.getenv("WECHAT_BOT_USER_ID", ""),
                os.getenv("WECHAT_BOT_ID", ""),
            ) if value
        }
        if not bot_candidates:
            return True
        return bool(mentions & bot_candidates)

    def _env_bool(self, name: str, default: bool) -> bool:
        value = os.getenv(name)
        if value is None:
            return default
        return value.lower() in {"1", "true", "yes", "on"}

    async def _send_stream_response(self, message: WSMessageCallback, content: str) -> None:
        """
        流式推送响应

        将响应内容分段推送，支持长文本分段显示
        """
        # 简单分段策略：按句子分割
        segments = self._split_content(content)
        await self._send_segments(message, segments)

    async def _send_segments(
        self,
        message: WSMessageCallback,
        segments: list[str],
        start_seq: int = 1,
        prefix_blocks: list[str] | None = None,
    ) -> None:
        """Send cumulative stream updates.

        WeCom refreshes the same stream message when stream.id is reused, so
        every update must contain all content that should remain visible.
        """
        if not segments:
            segments = ["诊断完成，但暂无可展示内容。"]

        seq = start_seq
        stream_id = self._stream_id(message)
        visible_blocks = [block for block in (prefix_blocks or []) if block.strip()]
        for i, segment in enumerate(segments):
            is_last = i == len(segments) - 1
            visible_blocks.append(segment)

            success = await self.ws_service.send_stream_chunk(
                req_id=message.req_id,
                stream_id=stream_id,
                content="\n\n".join(visible_blocks),
                seq=seq,
                finish=is_last,
            )

            if not success:
                print(f"[ERROR] 流式推送失败: seq={seq}")
                # 推送失败，尝试一次性发送完整内容
                fallback_blocks = [block for block in (prefix_blocks or []) if block.strip()] + segments
                await self.ws_service.send_complete_response(message.req_id, stream_id, "\n\n".join(fallback_blocks))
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

    def _stream_id(self, message: WSMessageCallback) -> str:
        return message.stream_id or message.msg_id or message.req_id

    def _progress_block(self, progress_lines: list[str]) -> str:
        if not progress_lines:
            return ""
        lines = ["【诊断过程】"]
        lines.extend(f"{index}. {line}" for index, line in enumerate(progress_lines, start=1))
        return "\n".join(lines)

    async def _send_markdown_report(self, message: WSMessageCallback, response: DiagnosisResponse) -> None:
        markdown = self.formatter.format_markdown_response(response)
        send_markdown = getattr(self.ws_service, "send_markdown_response", None)
        if send_markdown is not None:
            success = await send_markdown(message.req_id, markdown)
            if success:
                return

        segments = self.formatter.format_response(response)
        fallback_message = WSMessageCallback(
            callback_type=message.callback_type,
            bot_id=message.bot_id,
            user_id=message.user_id,
            req_id=message.req_id,
            msg_id=message.msg_id,
            chat_type=message.chat_type,
            chat_id=message.chat_id,
            content=message.content,
            stream_id=f"{self._stream_id(message)}-fallback",
            mentioned_list=message.mentioned_list,
        )
        await self._send_segments(fallback_message, segments)

    async def _send_error(self, message: WSMessageCallback, error: str) -> None:
        """发送错误消息"""
        await self.ws_service.send_complete_response(message.req_id, self._stream_id(message), error)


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
