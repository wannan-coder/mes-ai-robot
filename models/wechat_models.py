"""
企业微信消息模型 — Pydantic数据结构
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from pydantic import BaseModel, Field


class WeChatMessageType(str, Enum):
    """企微消息类型"""
    TEXT = "text"
    IMAGE = "image"
    VOICE = "voice"
    VIDEO = "video"
    LOCATION = "location"
    LINK = "link"
    EVENT = "event"


class ChatType(str, Enum):
    """聊天类型"""
    PRIVATE = "private"
    GROUP = "group"


class UserRole(str, Enum):
    """用户业务角色"""
    PRODUCTION = "production"
    SALES = "sales"
    CUSTOMER_SERVICE = "customer_service"
    OTHER = "other"


class WeChatMessage(BaseModel):
    """企微回调消息模型"""
    msg_type: WeChatMessageType
    from_user_id: str
    to_user_id: str
    chat_id: str | None = None
    is_group_chat: bool = False
    mentioned_list: list[str] = Field(default_factory=list)
    content: str = ""
    create_time: int = 0
    msg_id: str | None = None
    agent_id: str | None = None

    @property
    def chat_type(self) -> ChatType:
        return ChatType.GROUP if self.is_group_chat else ChatType.PRIVATE


class UserRoleInfo(BaseModel):
    """用户角色信息"""
    user_id: str
    wechat_user_id: str
    role: UserRole
    department_ids: list[int] = Field(default_factory=list)
    department_names: list[str] = Field(default_factory=list)
    cached_at: datetime
    expires_at: datetime

    def is_expired(self) -> bool:
        return datetime.now() >= self.expires_at
