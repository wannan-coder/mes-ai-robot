from __future__ import annotations

import unittest

from models.wechat_models import UserRole
from services.wechat_role_service import WeChatRoleService


class BrokenWeChatService:
    async def get_user_info(self, user_id: str):
        raise RuntimeError("no contact permission")


class WeChatRoleServiceTest(unittest.IsolatedAsyncioTestCase):
    async def test_user_role_falls_back_to_other_when_wechat_api_fails(self):
        service = WeChatRoleService(wechat_service=BrokenWeChatService())

        role = await service.get_user_role("zhangsan")

        self.assertEqual(UserRole.OTHER, role.role)
        self.assertEqual("wechat_zhangsan", role.user_id)
        self.assertEqual([], role.department_ids)


if __name__ == "__main__":
    unittest.main()
