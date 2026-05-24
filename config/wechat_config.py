"""
企业微信配置管理
"""

from __future__ import annotations

import base64
import os

from pydantic import BaseModel

from models.wechat_models import UserRole


# 部门ID到角色映射配置（企业需根据实际部门配置）
DEPARTMENT_ROLE_MAPPING: dict[int, UserRole] = {}


def _load_department_mapping_from_env() -> dict[int, UserRole]:
    """从环境变量加载部门角色映射"""
    mapping = {}

    # 从环境变量解析：WECHAT_DEPT_PRODUCTION=1,2,3
    for role_name, env_key in [
        (UserRole.PRODUCTION, "WECHAT_DEPT_PRODUCTION"),
        (UserRole.SALES, "WECHAT_DEPT_SALES"),
        (UserRole.CUSTOMER_SERVICE, "WECHAT_DEPT_CS"),
    ]:
        env_value = os.getenv(env_key, "")
        if env_value:
            for dept_id in env_value.split(","):
                dept_id = dept_id.strip()
                if dept_id:
                    try:
                        mapping[int(dept_id)] = role_name
                    except ValueError:
                        pass

    return mapping


def get_department_role_mapping() -> dict[int, UserRole]:
    """获取部门角色映射（优先环境变量，其次默认配置）"""
    env_mapping = _load_department_mapping_from_env()
    if env_mapping:
        return env_mapping
    return DEPARTMENT_ROLE_MAPPING


class WeChatConfig(BaseModel):
    """企微配置"""
    CORP_ID: str = os.getenv("WECHAT_CORP_ID", "")
    AGENT_ID: str = os.getenv("WECHAT_AGENT_ID", "")
    SECRET: str = os.getenv("WECHAT_SECRET", "")
    TOKEN: str = os.getenv("WECHAT_TOKEN", "")
    ENCODING_AES_KEY: str = os.getenv("WECHAT_ENCODING_AES_KEY", "")
    BOT_USER_ID: str = os.getenv("WECHAT_BOT_USER_ID", "")

    @property
    def AES_KEY(self) -> bytes:
        """生成AES密钥（EncodingAESKey是43位，补位到44位再Base64解码）"""
        if not self.ENCODING_AES_KEY:
            return b""
        return base64.b64decode(self.ENCODING_AES_KEY + "=")

    @property
    def AES_IV(self) -> bytes:
        """AES初始向量"""
        return self.AES_KEY[:16]

    def is_configured(self) -> bool:
        """检查配置是否完整"""
        return all([
            self.CORP_ID,
            self.AGENT_ID,
            self.SECRET,
            self.TOKEN,
            self.ENCODING_AES_KEY,
        ])