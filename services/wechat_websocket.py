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
import time
import hashlib
from typing import Any, Callable, Awaitable

import httpx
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
                self._status.error_message = str(e)
                self._status.reconnect_count += 1

                print(f"[ERROR] WebSocket连接失败 (尝试 {self._status.reconnect_count}/{self.ws_config.max_reconnect_attempts}): {e}")

                if self._running and self._status.reconnect_count < self.ws_config.max_reconnect_attempts:
                    self._status.state = WSConnectionState.RECONNECTING
                    await asyncio.sleep(self.ws_config.reconnect_delay)

        if self._status.reconnect_count >= self.ws_config.max_reconnect_attempts:
            print("[ERROR] WebSocket连接达到最大重试次数，停止服务")
            self._running = False
            self._status.state = WSConnectionState.DISCONNECTED

    async def _connect(self) -> None:
        """建立WebSocket连接"""
        # 生成认证参数
        timestamp = str(int(time.time()))
        nonce = hashlib.md5(timestamp.encode()).hexdigest()[:16]
        sign_str = f"{self.ws_config.bot_id}{timestamp}{nonce}{self.ws_config.bot_secret}"
        signature = hashlib.sha256(sign_str.encode()).hexdigest()

        # 构建连接URL
        ws_url = (
            f"{self.ws_config.ws_url}"
            f"?bot_id={self.ws_config.bot_id}"
            f"&timestamp={timestamp}"
            f"&nonce={nonce}"
            f"&signature={signature}"
        )

        print(f"[INFO] 正在连接WebSocket: {self.ws_config.ws_url}")
        print(f"[DEBUG] 认证参数: bot_id={self.ws_config.bot_id[:20]}..., timestamp={timestamp}, nonce={nonce}")
        self._log_message("system", {"action": "connecting", "url": self.ws_config.ws_url, "bot_id": self.ws_config.bot_id})

        self._status.state = WSConnectionState.AUTHENTICATING

        try:
            # 增加连接超时
            async with asyncio.timeout(30):
                async for ws in connect(ws_url, ping_interval=None):
                    self._ws = ws
                    self._status.state = WSConnectionState.CONNECTED
                    self._status.connected_at = time.time()
                    print("[INFO] WebSocket连接成功")
                    self._log_message("system", {"action": "connected", "connected_at": self._status.connected_at})

                    # 启动心跳任务
                    self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())

                    # 启动接收任务
                    self._receive_task = asyncio.create_task(self._receive_loop())

                    # 等待连接关闭
                    try:
                        await ws.wait_closed()
                    except Exception as e:
                        print(f"[WARN] WebSocket连接异常关闭: {e}")
                        self._log_message("error", {"action": "connection_closed", "error": str(e)})

                    # 连接断开，尝试重连
                    if self._running:
                        print("[INFO] WebSocket连接断开，准备重连...")
                        self._status.state = WSConnectionState.RECONNECTING
                        await asyncio.sleep(self.ws_config.reconnect_delay)
                        await self._connect_with_retry()
                    break
        except asyncio.TimeoutError:
            print("[ERROR] WebSocket连接超时（30秒）")
            self._log_message("error", {"action": "connect_timeout"})
            raise
        except Exception as e:
            print(f"[ERROR] WebSocket连接异常: {e}")
            self._log_message("error", {"action": "connect_error", "error": str(e)})
            raise

    async def _heartbeat_loop(self) -> None:
        """心跳保活循环"""
        while self._running and self._ws:
            try:
                await asyncio.sleep(self.ws_config.heartbeat_interval)

                if self._ws and self._ws.open:
                    # 发送心跳
                    heartbeat = json.dumps({"type": "heartbeat", "timestamp": int(time.time())})
                    await self._ws.send(heartbeat)
                    self._status.last_heartbeat_at = time.time()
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
            callback_type = data.get("callback_type", "")

            # 记录消息日志
            self._log_message("receive", data)

            # 心跳响应
            if data.get("type") == "heartbeat_ack":
                print("[DEBUG] 收到心跳响应")
                return

            # 根据回调类型分发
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
                print(f"[INFO] 收到其他消息: type={callback_type}")
                # 自定义回调
                if self._on_message:
                    await self._on_message(data)

        except json.JSONDecodeError as e:
            print(f"[ERROR] 消息JSON解析失败: {e}")
            self._log_message("error", {"raw": raw_message, "error": str(e)})
        except Exception as e:
            print(f"[ERROR] 消息处理异常: {e}")
            self._log_message("error", {"error": str(e)})

    # ============================================================
    # 发送消息方法
    # ============================================================

    async def send_stream_chunk(
        self,
        user_id: str,
        content: str,
        seq: int,
        finish: bool = False,
    ) -> bool:
        """
        发送流式消息片段

        Args:
            user_id: 用户ID
            content: 消息内容
            seq: 序号（从1开始递增）
            finish: 是否为最后一条

        Returns:
            是否发送成功
        """
        if not self._ws or not self._ws.open:
            print("[ERROR] WebSocket未连接")
            return False

        msg = WSSendMessage(
            user_id=user_id,
            content=content,
            seq=seq,
            finish=finish,
        )

        try:
            msg_json = msg.model_dump_json()
            await self._ws.send(msg_json)
            self._log_message("send", {"type": "stream", "user_id": user_id, "seq": seq, "finish": finish, "content": content[:100]})
            print(f"[DEBUG] 流式消息已发送: seq={seq}, finish={finish}")
            return True
        except Exception as e:
            print(f"[ERROR] 发送流式消息失败: {e}")
            self._log_message("error", {"action": "send_stream", "error": str(e)})
            return False

    async def send_welcome_message(self, user_id: str, content: str) -> bool:
        """发送欢迎消息（用户进入会话时）"""
        return await self.send_stream_chunk(
            user_id=user_id,
            content=content,
            seq=1,
            finish=True,
        )

    async def send_complete_response(
        self,
        user_id: str,
        content: str,
    ) -> bool:
        """发送完整响应（单条消息）"""
        return await self.send_stream_chunk(
            user_id=user_id,
            content=content,
            seq=1,
            finish=True,
        )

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
