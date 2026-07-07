"""
企业微信AI机器人 WebSocket 长连接消息模型
- 连接认证消息
- 回调消息（用户进入会话、用户消息、审批回调）
- 流式推送消息
"""

from __future__ import annotations

from enum import Enum
from pydantic import BaseModel, Field
from typing import Any


class WSCallbackType(str, Enum):
    """WebSocket 回调消息类型"""
    EVENT = "aibot_event_callback"           # 用户进入会话事件
    MESSAGE = "aibot_msg_callback"           # 用户发送消息
    APPROVAL = "aibot_approval_callback"     # 审批结果回调


class WSEventType(str, Enum):
    """会话事件类型"""
    ENTER = "enter_session"    # 用户进入会话
    EXIT = "exit_session"      # 用户退出会话


class WSMessageType(str, Enum):
    """WebSocket 消息类型（用于发送）"""
    STREAM = "aibot_send_msg"              # 流式推送消息
    APPROVAL_CREATE = "aibot_send_approval" # 创建审批单
    CARD = "aibot_send_card_msg"           # 发送卡片消息


class WSConnectionState(str, Enum):
    """WebSocket 连接状态"""
    CONNECTING = "connecting"
    CONNECTED = "connected"
    AUTHENTICATING = "authenticating"
    AUTHENTICATED = "authenticated"
    DISCONNECTED = "disconnected"
    RECONNECTING = "reconnecting"


# ============================================================
# 接收消息模型
# ============================================================

class WSBaseCallback(BaseModel):
    """回调消息基类"""
    callback_type: WSCallbackType
    bot_id: str
    user_id: str
    req_id: str = ""
    msg_id: str = ""
    chat_type: str = "single"  # single | group
    chat_id: str | None = None


class WSEventCallback(WSBaseCallback):
    """用户进入/退出会话事件"""
    callback_type: WSCallbackType = WSCallbackType.EVENT
    event_type: WSEventType
    welcome_code: str | None = None  # 用于发送欢迎语的凭证


class WSMessageCallback(WSBaseCallback):
    """用户发送的消息"""
    callback_type: WSCallbackType = WSCallbackType.MESSAGE
    content: str
    stream_id: str = ""
    mentioned_list: list[str] = Field(default_factory=list)  # @的用户列表


class WSApprovalCallback(WSBaseCallback):
    """审批结果回调"""
    callback_type: WSCallbackType = WSCallbackType.APPROVAL
    approval_id: str
    approval_status: int  # 1-通过 2-拒绝
    approval_reason: str | None = None
    approver_user_id: str | None = None
    original_request: dict[str, Any] = Field(default_factory=dict)


# ============================================================
# 发送消息模型
# ============================================================

class WSSendMessage(BaseModel):
    """流式推送消息"""
    cmd: str = "aibot_respond_msg"
    req_id: str = ""
    content: str
    stream_id: str = ""
    seq: int = 1           # 本地日志序号，从1开始递增
    finish: bool = False  # 是否为最后一条消息


class WSCardMessage(BaseModel):
    """卡片消息"""
    msg_type: WSMessageType = WSMessageType.CARD
    user_id: str
    card_type: str
    card_data: dict[str, Any]


class WSApprovalCreate(BaseModel):
    """创建审批单"""
    msg_type: WSMessageType = WSMessageType.APPROVAL_CREATE
    user_id: str
    approval_title: str
    approval_content: str
    approval_data: dict[str, Any] = Field(default_factory=dict)
    approver_user_ids: list[str] = Field(default_factory=list)


# ============================================================
# WebSocket 状态与配置
# ============================================================

class WSConnectionConfig(BaseModel):
    """WebSocket 连接配置"""
    bot_id: str
    bot_secret: str
    ws_url: str = "wss://openws.work.weixin.qq.com"
    heartbeat_interval: int = 30     # 心跳间隔（秒）
    reconnect_delay: int = 5         # 断线重连延迟（秒）
    max_reconnect_attempts: int = 10  # 最大重连次数
    receive_timeout: int = 60        # 接收消息超时（秒）


class WSConnectionStatus(BaseModel):
    """WebSocket 连接状态"""
    state: WSConnectionState = WSConnectionState.DISCONNECTED
    connected_at: float | None = None
    last_heartbeat_at: float | None = None
    last_message_at: float | None = None
    reconnect_count: int = 0
    message_count: int = 0
    error_count: int = 0
    error_message: str | None = None
