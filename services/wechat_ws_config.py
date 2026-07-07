from __future__ import annotations

import os
from typing import Any


def wechat_ws_config_status() -> dict[str, Any]:
    bot_id = os.getenv("WECHAT_BOT_ID", "")
    bot_secret = os.getenv("WECHAT_BOT_SECRET", "")
    missing = []
    if not bot_id:
        missing.append("WECHAT_BOT_ID")
    if not bot_secret:
        missing.append("WECHAT_BOT_SECRET")
    return {
        "mode": os.getenv("WECHAT_CONNECTION_MODE", "http"),
        "bot_id_configured": bool(bot_id),
        "bot_id_preview": f"{bot_id[:8]}..." if bot_id else "",
        "bot_secret_configured": bool(bot_secret),
        "missing": missing,
        "agent_entry": os.getenv("WECHAT_AGENT_ENTRY", "support_diagnosis"),
        "group_mention_only": os.getenv("WECHAT_GROUP_MENTION_ONLY", "true"),
        "output_format": os.getenv("WECHAT_OUTPUT_FORMAT", "plain"),
    }
