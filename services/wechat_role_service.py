"""
用户角色识别服务
- 调用企微API获取用户部门信息
- 部门ID到业务角色的映射
- Redis缓存角色信息（避免频繁API调用）
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from models.wechat_models import UserRole, UserRoleInfo
from config.wechat_config import WeChatConfig, get_department_role_mapping
from services.wechat_service import WeChatService


class WeChatRoleService:
    """用户角色识别服务"""

    CACHE_PREFIX = "wechat:role:"
    CACHE_TTL_HOURS = 24

    def __init__(
        self,
        config: WeChatConfig | None = None,
        wechat_service: WeChatService | None = None,
        redis_client: Any = None,
    ):
        self.config = config or WeChatConfig()
        self.wechat_service = wechat_service or WeChatService(config)
        self._redis = redis_client
        self._fallback_cache: dict[str, UserRoleInfo] = {}

    async def get_user_role(self, wechat_user_id: str) -> UserRoleInfo:
        """获取用户角色信息（缓存优先）"""
        cache_key = f"{self.CACHE_PREFIX}{wechat_user_id}"

        # 1. 检查缓存
        cached = await self._get_from_cache(cache_key)
        if cached and not cached.is_expired():
            return cached

        # 2. 调用企微API获取用户信息；长连接机器人可以在无通讯录权限时继续诊断。
        try:
            user_info = await self.wechat_service.get_user_info(wechat_user_id)
        except Exception:
            role_info = self._fallback_role(wechat_user_id)
            await self._save_to_cache(cache_key, role_info)
            return role_info

        # 3. 映射部门到角色
        role = self._map_department_to_role(user_info.get("department", []))

        # 4. 构建UserRoleInfo
        role_info = UserRoleInfo(
            user_id=f"wechat_{wechat_user_id}",
            wechat_user_id=wechat_user_id,
            role=role,
            department_ids=user_info.get("department", []),
            department_names=[],  # 可后续补充
            cached_at=datetime.now(),
            expires_at=datetime.now() + timedelta(hours=self.CACHE_TTL_HOURS),
        )

        # 5. 缓存
        await self._save_to_cache(cache_key, role_info)

        return role_info

    def _fallback_role(self, wechat_user_id: str) -> UserRoleInfo:
        now = datetime.now()
        return UserRoleInfo(
            user_id=f"wechat_{wechat_user_id}",
            wechat_user_id=wechat_user_id,
            role=UserRole.OTHER,
            department_ids=[],
            department_names=[],
            cached_at=now,
            expires_at=now + timedelta(hours=self.CACHE_TTL_HOURS),
        )

    def _map_department_to_role(self, department_ids: list[int]) -> UserRole:
        """部门ID到角色映射"""
        mapping = get_department_role_mapping()

        for dept_id in department_ids:
            if dept_id in mapping:
                return mapping[dept_id]

        return UserRole.OTHER

    async def _get_from_cache(self, key: str) -> UserRoleInfo | None:
        """从缓存获取"""
        # Redis 缓存
        if self._redis:
            try:
                data = await self._redis.get(key)
                if data:
                    return UserRoleInfo.model_validate_json(data)
            except Exception:
                pass

        # 内存缓存（fallback）
        return self._fallback_cache.get(key)

    async def _save_to_cache(self, key: str, role_info: UserRoleInfo) -> None:
        """保存到缓存"""
        # Redis 缓存
        if self._redis:
            try:
                ttl_seconds = self.CACHE_TTL_HOURS * 3600
                await self._redis.set(
                    key,
                    role_info.model_dump_json(),
                    ex=ttl_seconds,
                )
            except Exception:
                pass

        # 内存缓存（fallback）
        self._fallback_cache[key] = role_info

    async def clear_cache(self, wechat_user_id: str) -> None:
        """清除用户缓存"""
        cache_key = f"{self.CACHE_PREFIX}{wechat_user_id}"

        if self._redis:
            try:
                await self._redis.delete(cache_key)
            except Exception:
                pass

        self._fallback_cache.pop(cache_key, None)
