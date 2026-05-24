"""
企业微信API调用封装
- access_token自动刷新与缓存
- 发送消息API
"""

from __future__ import annotations

import httpx
from datetime import datetime, timedelta
from typing import Any

from config.wechat_config import WeChatConfig


class WeChatService:
    """企微API服务封装"""

    BASE_URL = "https://qyapi.weixin.qq.com/cgi-bin"

    def __init__(self, config: WeChatConfig | None = None):
        self.config = config or WeChatConfig()
        self._access_token: str | None = None
        self._token_expires_at: datetime | None = None
        self._token_lock = False

    async def get_access_token(self) -> str:
        """获取access_token（自动刷新）"""
        if self._access_token and self._token_expires_at:
            if datetime.now() < self._token_expires_at - timedelta(minutes=5):
                return self._access_token

        url = f"{self.BASE_URL}/gettoken"
        params = {
            "corpid": self.config.CORP_ID,
            "corpsecret": self.config.SECRET,
        }

        async with httpx.AsyncClient() as client:
            response = await client.get(url, params=params, timeout=30)
            data = response.json()

        if data.get("errcode", 0) != 0:
            raise RuntimeError(f"获取token失败: {data.get('errmsg')}")

        self._access_token = data["access_token"]
        self._token_expires_at = datetime.now() + timedelta(seconds=data["expires_in"])

        return self._access_token

    async def send_message(
        self,
        user_id: str,
        message: str,
        chat_id: str | None = None,
    ) -> dict[str, Any]:
        """发送消息（区分私聊和群聊）"""
        access_token = await self.get_access_token()

        if chat_id:
            return await self._send_group_message(access_token, chat_id, message)
        else:
            return await self._send_private_message(access_token, user_id, message)

    async def _send_private_message(
        self,
        access_token: str,
        user_id: str,
        message: str,
    ) -> dict[str, Any]:
        """发送私聊消息"""
        url = f"{self.BASE_URL}/message/send?access_token={access_token}"
        payload = {
            "touser": user_id,
            "msgtype": "text",
            "agentid": self.config.AGENT_ID,
            "text": {"content": message},
            "safe": 0,
        }

        async with httpx.AsyncClient() as client:
            response = await client.post(url, json=payload, timeout=30)
            return response.json()

    async def _send_group_message(
        self,
        access_token: str,
        chat_id: str,
        message: str,
    ) -> dict[str, Any]:
        """发送群聊消息"""
        url = f"{self.BASE_URL}/appchat/send?access_token={access_token}"
        payload = {
            "chatid": chat_id,
            "msgtype": "text",
            "text": {"content": message},
        }

        async with httpx.AsyncClient() as client:
            response = await client.post(url, json=payload, timeout=30)
            return response.json()

    async def get_user_info(self, user_id: str) -> dict[str, Any]:
        """获取用户详细信息"""
        access_token = await self.get_access_token()
        url = f"{self.BASE_URL}/user/get?access_token={access_token}&userid={user_id}"

        async with httpx.AsyncClient() as client:
            response = await client.get(url, timeout=30)
            data = response.json()

        if data.get("errcode", 0) != 0:
            raise RuntimeError(f"获取用户信息失败: {data.get('errmsg')}")

        return data

    async def get_department_info(self, dept_id: int) -> dict[str, Any]:
        """获取部门信息"""
        access_token = await self.get_access_token()
        url = f"{self.BASE_URL}/department/get?access_token={access_token}&id={dept_id}"

        async with httpx.AsyncClient() as client:
            response = await client.get(url, timeout=30)
            data = response.json()

        if data.get("errcode", 0) != 0:
            raise RuntimeError(f"获取部门信息失败: {data.get('errmsg')}")

        return data
