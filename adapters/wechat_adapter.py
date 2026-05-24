"""
企业微信消息适配器
- 签名验证与消息解密（AES-256-CBC）
- XML消息解析（群聊/私聊区分）
- @机器人检测
- 转换为ChatRequest格式
"""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad
from datetime import datetime
from typing import Any

from models.wechat_models import WeChatMessage, WeChatMessageType
from config.wechat_config import WeChatConfig


class WeChatAdapter:
    """企微消息适配器"""

    BLOCK_SIZE = 32
    AES_BLOCK_SIZE = 16

    def __init__(self, config: WeChatConfig | None = None):
        self.config = config or WeChatConfig()

    def verify_signature(
        self,
        msg_signature: str,
        timestamp: str,
        nonce: str,
        body: bytes | str,
    ) -> bool:
        """验证企微消息签名"""
        token = self.config.TOKEN
        if not token:
            return False

        body_str = body if isinstance(body, str) else body.decode("utf-8")
        arr = sorted([token, timestamp, nonce, body_str])
        sha1 = hashlib.sha1("".join(arr).encode()).hexdigest()
        return sha1 == msg_signature

    def decrypt_message(self, encrypted_msg: str) -> str:
        """AES解密企微消息"""
        key = self.config.AES_KEY
        if not key:
            raise ValueError("未配置EncodingAESKey")

        from base64 import b64decode

        encrypted_data = b64decode(encrypted_msg)

        cipher = AES.new(key, AES.MODE_CBC, iv=key[: self.AES_BLOCK_SIZE])
        decrypted = cipher.decrypt(encrypted_data)

        # 移除PKCS7填充
        try:
            decrypted = unpad(decrypted, self.AES_BLOCK_SIZE)
        except ValueError:
            pass

        # 企微消息格式：random(16) + msg_len(4) + msg + corp_id
        msg_len = int.from_bytes(decrypted[16:20], "big")
        msg_content = decrypted[20 : 20 + msg_len].decode("utf-8")

        return msg_content

    def parse_message(self, xml_content: str) -> WeChatMessage:
        """解析企微XML消息"""
        root = ET.fromstring(xml_content)

        msg_type_str = self._get_text(root, "MsgType", "text")
        from_user = self._get_text(root, "FromUserName", "")
        to_user = self._get_text(root, "ToUserName", "")
        create_time = int(self._get_text(root, "CreateTime", "0"))

        # 群聊检测
        is_group = False
        chat_id = None
        mentioned_list: list[str] = []

        chat_id_elem = root.find("ChatId")
        if chat_id_elem is not None and chat_id_elem.text:
            is_group = True
            chat_id = chat_id_elem.text

            # 解析@列表
            mentioned_elem = root.find("MentionedList")
            if mentioned_elem is not None and mentioned_elem.text:
                mentioned_list = mentioned_elem.text.split("|")

        content = ""
        msg_type = WeChatMessageType.TEXT

        try:
            msg_type = WeChatMessageType(msg_type_str)
        except ValueError:
            msg_type = WeChatMessageType.TEXT

        if msg_type == WeChatMessageType.TEXT:
            content = self._get_text(root, "Content", "")

        return WeChatMessage(
            msg_type=msg_type,
            from_user_id=from_user,
            to_user_id=to_user,
            chat_id=chat_id,
            is_group_chat=is_group,
            mentioned_list=mentioned_list,
            content=content,
            create_time=create_time,
            msg_id=self._get_text(root, "MsgId"),
            agent_id=self._get_text(root, "AgentID"),
        )

    def is_bot_mentioned(self, message: WeChatMessage) -> bool:
        """检测是否@了机器人"""
        if not message.is_group_chat:
            return True

        bot_id = self.config.BOT_USER_ID
        return bot_id in message.mentioned_list

    def convert_to_chat_request(
        self,
        message: WeChatMessage,
        role_info: Any = None,
    ) -> dict[str, Any]:
        """转换为系统内部的ChatRequest"""
        from_user = message.from_user_id

        # 生成会话ID：区分群聊和私聊
        if message.is_group_chat and message.chat_id:
            session_id = f"wx_group_{message.chat_id}_{datetime.now().strftime('%Y%m%d')}"
        else:
            session_id = f"wx_{from_user}_{datetime.now().strftime('%Y%m%d')}"

        request_data = {
            "message": message.content,
            "user_id": f"wechat_{from_user}",
            "session_id": session_id,
            "source": "wechat",
            "chat_type": message.chat_type.value,
            "wechat_user_id": from_user,
            "wechat_chat_id": message.chat_id,
        }

        if role_info:
            request_data["user_role"] = role_info.role.value
            request_data["department_ids"] = role_info.department_ids

        return request_data

    def _get_text(self, root: ET.Element, tag: str, default: str = "") -> str:
        """安全获取XML节点文本"""
        elem = root.find(tag)
        return elem.text if elem is not None and elem.text else default
