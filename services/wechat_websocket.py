"""
企业微信AI机器人 WebSocket 长连接服务
- 认证连接
- 心跳保活
- 消息收发
- 断线重连
- 流式推送
"""

from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from typing import Any, Callable, Awaitable

from websockets.client import WebSocketClientProtocol, connect

from models.wechat_ws_models import (
    WSConnectionConfig,
    WSConnectionState,
    WSConnectionStatus,
    WSCallbackType,
    WSEventCallback,
    WSMessageCallback,
    WSApprovalCallback,
    WSSendMessage,
    WSEventType,
)
from config.wechat_config import WeChatConfig


class WeChatWebSocketService:
    """企业微信AI机器人 WebSocket 长连接服务"""

    def __init__(
        self,
        config: WeChatConfig | None = None,
        on_message: Callable[[Any], Awaitable[None]] | None = None,
    ):
        self.config = config or WeChatConfig()
        self.ws_config = self._build_ws_config()

        # 回调函数
        self._on_message = on_message
        self._on_event: Callable[[WSEventCallback], Awaitable[None]] | None = None
        self._on_user_message: Callable[[WSMessageCallback], Awaitable[None]] | None = None
        self._on_approval: Callable[[WSApprovalCallback], Awaitable[None]] | None = None

        # 连接状态
        self._ws: WebSocketClientProtocol | None = None
        self._status = WSConnectionStatus()
        self._running = False
        self._heartbeat_task: asyncio.Task | None = None
        self._receive_task: asyncio.Task | None = None

        # 消息日志（最近100条）
        self._message_log: list[dict[str, Any]] = []
        self._max_log_size = 100

    def _build_ws_config(self) -> WSConnectionConfig:
        """构建WebSocket配置"""
        import os
        return WSConnectionConfig(
            bot_id=os.getenv("WECHAT_BOT_ID", ""),
            bot_secret=os.getenv("WECHAT_BOT_SECRET", ""),
            heartbeat_interval=int(os.getenv("WECHAT_WS_HEARTBEAT_INTERVAL", "30")),
            reconnect_delay=int(os.getenv("WECHAT_WS_RECONNECT_DELAY", "5")),
            max_reconnect_attempts=int(os.getenv("WECHAT_WS_MAX_RECONNECT", "10")),
            receive_timeout=int(os.getenv("WECHAT_WS_RECEIVE_TIMEOUT", "60")),
        )

    def set_callbacks(
        self,
        on_event: Callable[[WSEventCallback], Awaitable[None]] | None = None,
        on_user_message: Callable[[WSMessageCallback], Awaitable[None]] | None = None,
        on_approval: Callable[[WSApprovalCallback], Awaitable[None]] | None = None,
    ):
        """设置各类消息回调"""
        self._on_event = on_event
        self._on_user_message = on_user_message
        self._on_approval = on_approval

    async def start(self) -> None:
        """启动WebSocket服务"""
        if self._running:
            print("[WARN] WebSocket服务已在运行")
            return

        self._running = True
        self._status.state = WSConnectionState.CONNECTING

        await self._connect_with_retry()

    async def stop(self) -> None:
        """停止WebSocket服务"""
        self._running = False

        # 取消任务
        if self._heartbeat_task:
            self._heartbeat_task.cancel()
            try:
                await self._heartbeat_task
            except asyncio.CancelledError:
                pass

        if self._receive_task:
            self._receive_task.cancel()
            try:
                await self._receive_task
            except asyncio.CancelledError:
                pass

        # 关闭连接
        if self._ws:
            await self._ws.close()
            self._ws = None

        self._status.state = WSConnectionState.DISCONNECTED
        print("[INFO] WebSocket服务已停止")

    async def _connect_with_retry(self) -> None:
        """带重试的连接"""
        while self._running and self._status.reconnect_count < self.ws_config.max_reconnect_attempts:
            try:
                await self._connect()
                # 连接成功，重置重连计数
                self._status.reconnect_count = 0
                break
            except Exception as e:
                self._status.error_count += 1
                self._status.error_message = self._format_exception(e)
                self._status.reconnect_count += 1

                print(f"[ERROR] WebSocket连接失败 (尝试 {self._status.reconnect_count}/{self.ws_config.max_reconnect_attempts}): {self._status.error_message}")

                if self._running and self._status.reconnect_count < self.ws_config.max_reconnect_attempts:
                    self._status.state = WSConnectionState.RECONNECTING
                    await asyncio.sleep(self.ws_config.reconnect_delay)

        if self._status.reconnect_count >= self.ws_config.max_reconnect_attempts:
            print("[ERROR] WebSocket连接达到最大重试次数，停止服务")
            self._running = False
            self._status.state = WSConnectionState.DISCONNECTED

    async def _connect(self) -> None:
        """建立WebSocket连接"""
        print(f"[INFO] 正在连接WebSocket: {self.ws_config.ws_url}")
        self._log_message("system", {"action": "connecting", "url": self.ws_config.ws_url, "bot_id": self._preview(self.ws_config.bot_id)})

        self._status.state = WSConnectionState.AUTHENTICATING

        try:
            ws = await asyncio.wait_for(
                connect(self.ws_config.ws_url, ping_interval=None, open_timeout=30),
                timeout=30,
            )
            self._ws = ws

            await self._subscribe()

            self._status.state = WSConnectionState.CONNECTED
            self._status.connected_at = time.time()
            self._status.error_message = None
            print("[INFO] WebSocket连接成功")
            self._log_message("system", {"action": "connected", "connected_at": self._status.connected_at})

            # 启动心跳任务
            self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())

            # 启动接收任务
            self._receive_task = asyncio.create_task(self._receive_loop())

            # 等待连接关闭；不要把正常长连接生命周期放进建连超时里。
            try:
                await ws.wait_closed()
            except Exception as e:
                error = self._format_exception(e)
                print(f"[WARN] WebSocket连接异常关闭: {error}")
                self._log_message("error", {"action": "connection_closed", "error": error})

            # 连接断开，尝试重连
            if self._running:
                print("[INFO] WebSocket连接断开，准备重连...")
                self._status.state = WSConnectionState.RECONNECTING
                await asyncio.sleep(self.ws_config.reconnect_delay)
                await self._connect_with_retry()
        except asyncio.TimeoutError:
            print("[ERROR] WebSocket连接超时（30秒）")
            self._log_message("error", {"action": "connect_timeout"})
            raise
        except Exception as e:
            error = self._format_exception(e)
            print(f"[ERROR] WebSocket连接异常: {error}")
            self._log_message("error", {"action": "connect_error", "error": error})
            raise

    async def _subscribe(self) -> None:
        """按企业微信官方协议发送 aibot_subscribe 订阅请求。"""
        if not self._ws:
            raise RuntimeError("WebSocket尚未建立，无法订阅")

        req_id = self._make_req_id()
        payload = {
            "cmd": "aibot_subscribe",
            "headers": {"req_id": req_id},
            "body": {
                "bot_id": self.ws_config.bot_id,
                "secret": self.ws_config.bot_secret,
            },
        }

        await self._ws.send(json.dumps(payload, ensure_ascii=False))
        self._log_message(
            "send",
            {
                "cmd": "aibot_subscribe",
                "req_id": req_id,
                "bot_id": self._preview(self.ws_config.bot_id),
            },
        )

        raw_response = await asyncio.wait_for(self._ws.recv(), timeout=15)
        response = json.loads(raw_response)
        self._log_message("receive", response)

        errcode = int(response.get("errcode", -1))
        if errcode != 0:
            errmsg = response.get("errmsg", "unknown error")
            raise RuntimeError(f"aibot_subscribe failed: errcode={errcode}, errmsg={errmsg}")

        print("[INFO] WebSocket订阅成功")

    async def _heartbeat_loop(self) -> None:
        """心跳保活循环"""
        while self._running and self._ws:
            try:
                await asyncio.sleep(self.ws_config.heartbeat_interval)

                if self._ws_is_open():
                    # 发送心跳
                    req_id = self._make_req_id()
                    heartbeat = {
                        "cmd": "ping",
                        "headers": {"req_id": req_id},
                    }
                    await self._ws.send(json.dumps(heartbeat, ensure_ascii=False))
                    self._status.last_heartbeat_at = time.time()
                    self._log_message("send", {"cmd": "ping", "req_id": req_id})
                    print("[DEBUG] 心跳发送成功")

            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[ERROR] 心跳发送失败: {e}")
                break

    async def _receive_loop(self) -> None:
        """消息接收循环"""
        while self._running and self._ws:
            try:
                # 设置超时
                message = await asyncio.wait_for(
                    self._ws.recv(),
                    timeout=self.ws_config.receive_timeout
                )

                self._status.last_message_at = time.time()
                self._status.message_count += 1

                # 解析并处理消息
                await self._handle_message(message)

            except asyncio.TimeoutError:
                print("[WARN] 接收消息超时")
                continue
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[ERROR] 接收消息异常: {e}")
                self._status.error_count += 1
                break

    async def _handle_message(self, raw_message: str) -> None:
        """处理接收到的消息"""
        try:
            data = json.loads(raw_message)
            cmd = data.get("cmd", "")
            callback_type = data.get("callback_type", "")

            # 记录消息日志
            self._log_message("receive", data)

            if self._is_ack_message(data):
                print(f"[DEBUG] 收到企业微信响应: errcode={data.get('errcode')}, errmsg={data.get('errmsg')}")
                return

            if cmd == "pong":
                print("[DEBUG] 收到心跳响应 pong")
                return

            # 企业微信官方长连接协议使用 cmd + headers + body。
            if cmd == WSCallbackType.MESSAGE.value:
                callback = self._build_official_message_callback(data)
                print(f"[INFO] 收到用户消息: user={callback.user_id}, content={callback.content[:50]}...")
                if self._on_user_message:
                    await self._on_user_message(callback)
                return

            if cmd == WSCallbackType.EVENT.value:
                callback = self._build_official_event_callback(data)
                if callback is None:
                    print(f"[INFO] 收到暂未处理的事件回调: {data.get('body', {}).get('event', {})}")
                    if self._on_message:
                        await self._on_message(data)
                    return
                print(f"[INFO] 收到事件回调: {callback.event_type.value}, user={callback.user_id}")
                if self._on_event:
                    await self._on_event(callback)
                return

            if cmd == WSCallbackType.APPROVAL.value:
                callback = WSApprovalCallback.model_validate(data)
                print(f"[INFO] 收到审批回调: approval_id={callback.approval_id}, status={callback.approval_status}")
                if self._on_approval:
                    await self._on_approval(callback)
                return

            # 兼容旧的内部测试/模拟消息结构。
            if callback_type == WSCallbackType.EVENT.value:
                callback = WSEventCallback.model_validate(data)
                print(f"[INFO] 收到事件回调: {callback.event_type.value}, user={callback.user_id}")
                if self._on_event:
                    await self._on_event(callback)

            elif callback_type == WSCallbackType.MESSAGE.value:
                callback = WSMessageCallback.model_validate(data)
                print(f"[INFO] 收到用户消息: user={callback.user_id}, content={callback.content[:50]}...")
                if self._on_user_message:
                    await self._on_user_message(callback)

            elif callback_type == WSCallbackType.APPROVAL.value:
                callback = WSApprovalCallback.model_validate(data)
                print(f"[INFO] 收到审批回调: approval_id={callback.approval_id}, status={callback.approval_status}")
                if self._on_approval:
                    await self._on_approval(callback)

            else:
                print(f"[INFO] 收到其他消息: cmd={cmd}, type={callback_type}")
                # 自定义回调
                if self._on_message:
                    await self._on_message(data)

        except json.JSONDecodeError as e:
            print(f"[ERROR] 消息JSON解析失败: {e}")
            self._log_message("error", {"raw": raw_message, "error": str(e)})
        except Exception as e:
            print(f"[ERROR] 消息处理异常: {e}")
            self._log_message("error", {"error": str(e)})

    def _build_official_message_callback(self, data: dict[str, Any]) -> WSMessageCallback:
        headers = data.get("headers") or {}
        body = data.get("body") or {}
        from_info = body.get("from") or {}
        text = body.get("text") or {}
        msg_id = body.get("msgid") or ""
        req_id = headers.get("req_id") or ""
        chat_type = body.get("chattype") or "single"

        mentioned_list = body.get("mentioned_list") or body.get("mentions") or []
        if chat_type == "group" and not mentioned_list:
            # 官方长连接只在群聊 @ 机器人时推送消息回调，这里补上机器人标识，
            # 让处理器的默认 @ 保护继续生效。
            mentioned_list = [self.ws_config.bot_id]

        return WSMessageCallback(
            callback_type=WSCallbackType.MESSAGE,
            bot_id=body.get("aibotid") or self.ws_config.bot_id,
            user_id=from_info.get("userid") or "",
            req_id=req_id,
            msg_id=msg_id,
            stream_id=msg_id or req_id or self._make_req_id(),
            chat_type=chat_type,
            chat_id=body.get("chatid"),
            content=self._strip_leading_mention(text.get("content") or ""),
            mentioned_list=mentioned_list,
        )

    def _build_official_event_callback(self, data: dict[str, Any]) -> WSEventCallback | None:
        headers = data.get("headers") or {}
        body = data.get("body") or {}
        from_info = body.get("from") or {}
        event = body.get("event") or {}
        event_type_raw = event.get("eventtype") or ""

        if event_type_raw == "enter_chat":
            event_type = WSEventType.ENTER
        elif event_type_raw == "exit_chat":
            event_type = WSEventType.EXIT
        else:
            return None

        return WSEventCallback(
            callback_type=WSCallbackType.EVENT,
            bot_id=body.get("aibotid") or self.ws_config.bot_id,
            user_id=from_info.get("userid") or "",
            req_id=headers.get("req_id") or "",
            msg_id=body.get("msgid") or "",
            chat_type=body.get("chattype") or "single",
            chat_id=body.get("chatid"),
            event_type=event_type,
        )

    # ============================================================
    # 发送消息方法
    # ============================================================

    async def send_stream_chunk(
        self,
        req_id: str,
        stream_id: str,
        content: str,
        seq: int,
        finish: bool = False,
    ) -> bool:
        """
        发送流式消息片段

        Args:
            req_id: 透传企业微信消息回调中的 req_id
            stream_id: 同一条流式消息的关联ID
            content: 消息内容
            seq: 序号（从1开始递增）
            finish: 是否为最后一条

        Returns:
            是否发送成功
        """
        if not self._ws_is_open():
            print("[ERROR] WebSocket未连接")
            return False

        msg = WSSendMessage(
            req_id=req_id,
            stream_id=stream_id,
            content=content,
            seq=seq,
            finish=finish,
        )

        try:
            msg_json = self._build_stream_payload(msg)
            await self._ws.send(msg_json)
            self._log_message(
                "send",
                {
                    "cmd": msg.cmd,
                    "req_id": req_id,
                    "stream_id": stream_id,
                    "seq": seq,
                    "finish": finish,
                    "content": content[:100],
                },
            )
            print(f"[DEBUG] 流式消息已发送: seq={seq}, finish={finish}")
            return True
        except Exception as e:
            print(f"[ERROR] 发送流式消息失败: {e}")
            self._log_message("error", {"action": "send_stream", "error": str(e)})
            return False

    async def send_welcome_message(self, req_id: str, content: str) -> bool:
        """发送欢迎消息（用户进入会话时）"""
        if not self._ws_is_open():
            print("[ERROR] WebSocket未连接")
            return False

        payload = {
            "cmd": "aibot_respond_welcome_msg",
            "headers": {"req_id": req_id},
            "body": {
                "msgtype": "text",
                "text": {"content": content},
            },
        }
        try:
            await self._ws.send(json.dumps(payload, ensure_ascii=False))
            self._log_message("send", {"cmd": "aibot_respond_welcome_msg", "req_id": req_id, "content": content[:100]})
            return True
        except Exception as e:
            print(f"[ERROR] 发送欢迎语失败: {e}")
            self._log_message("error", {"action": "send_welcome", "error": str(e)})
            return False

    async def send_complete_response(
        self,
        req_id: str,
        stream_id: str,
        content: str,
    ) -> bool:
        """发送完整响应（单条消息）"""
        return await self.send_stream_chunk(
            req_id=req_id,
            stream_id=stream_id,
            content=content,
            seq=1,
            finish=True,
        )

    async def send_markdown_response(self, req_id: str, content: str) -> bool:
        """发送企业微信 markdown 普通回复。"""
        if not self._ws_is_open():
            print("[ERROR] WebSocket未连接")
            return False

        payload = {
            "cmd": "aibot_respond_msg",
            "headers": {"req_id": req_id},
            "body": {
                "msgtype": "markdown",
                "markdown": {"content": content},
            },
        }
        try:
            await self._ws.send(json.dumps(payload, ensure_ascii=False))
            self._log_message("send", {"cmd": "aibot_respond_msg", "msgtype": "markdown", "req_id": req_id, "content": content[:100]})
            return True
        except Exception as e:
            print(f"[ERROR] 发送Markdown消息失败: {e}")
            self._log_message("error", {"action": "send_markdown", "error": str(e)})
            return False

    def _build_stream_payload(self, msg: WSSendMessage) -> str:
        payload = {
            "cmd": msg.cmd,
            "headers": {"req_id": msg.req_id},
            "body": {
                "msgtype": "stream",
                "stream": {
                    "id": msg.stream_id,
                    "finish": msg.finish,
                    "content": msg.content,
                    "feedback": {"id": msg.stream_id},
                },
            },
        }
        return json.dumps(payload, ensure_ascii=False)

    # ============================================================
    # 状态查询
    # ============================================================

    @property
    def is_connected(self) -> bool:
        """是否已连接"""
        return self._status.state in (
            WSConnectionState.CONNECTED,
            WSConnectionState.AUTHENTICATED,
        )

    def get_status(self) -> WSConnectionStatus:
        """获取连接状态"""
        return self._status

    def get_message_log(self, last_n: int = 50) -> list[dict[str, Any]]:
        """获取消息日志"""
        return self._message_log[-last_n:]

    def _log_message(self, direction: str, data: dict[str, Any]) -> None:
        """记录消息日志"""
        import time
        log_entry = {
            "timestamp": time.time(),
            "direction": direction,  # receive / send / error
            "data": data,
        }
        self._message_log.append(log_entry)
        # 保持日志大小
        if len(self._message_log) > self._max_log_size:
            self._message_log = self._message_log[-self._max_log_size:]

    def _preview(self, value: str) -> str:
        return f"{value[:8]}..." if value else ""

    def _make_req_id(self) -> str:
        return uuid.uuid4().hex

    def _ws_is_open(self) -> bool:
        return bool(self._ws and getattr(self._ws, "open", False))

    def _is_ack_message(self, data: dict[str, Any]) -> bool:
        return "errcode" in data and "body" not in data and data.get("cmd") != WSCallbackType.MESSAGE.value

    def _format_exception(self, exc: Exception) -> str:
        response = getattr(exc, "response", None)
        status_code = getattr(response, "status_code", None)
        if status_code:
            return f"{type(exc).__name__}: HTTP {status_code}"
        text = str(exc)
        return f"{type(exc).__name__}: {text}" if text else type(exc).__name__

    def _strip_leading_mention(self, content: str) -> str:
        return re.sub(r"^\s*@\S+\s*", "", content or "").strip()

    async def send_card_message(self, user_id: str, card_type: str, card_data: dict[str, Any]) -> bool:
        """发送卡片消息"""
        from models.wechat_ws_models import WSCardMessage

        if not self._ws or not self._ws.open:
            print("[ERROR] WebSocket未连接")
            return False

        msg = WSCardMessage(
            user_id=user_id,
            card_type=card_type,
            card_data=card_data,
        )

        try:
            await self._ws.send(msg.model_dump_json())
            return True
        except Exception as e:
            print(f"[ERROR] 发送卡片消息失败: {e}")
            return False

    async def create_approval(
        self,
        user_id: str,
        title: str,
        content: str,
        approver_user_ids: list[str],
        approval_data: dict[str, Any] | None = None,
    ) -> bool:
        """创建审批单"""
        from models.wechat_ws_models import WSApprovalCreate

        if not self._ws or not self._ws.open:
            print("[ERROR] WebSocket未连接")
            return False

        msg = WSApprovalCreate(
            user_id=user_id,
            approval_title=title,
            approval_content=content,
            approver_user_ids=approver_user_ids,
            approval_data=approval_data or {},
        )

        try:
            await self._ws.send(msg.model_dump_json())
            return True
        except Exception as e:
            print(f"[ERROR] 创建审批单失败: {e}")
            return False
