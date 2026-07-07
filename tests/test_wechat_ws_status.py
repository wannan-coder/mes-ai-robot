from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from services.wechat_ws_config import wechat_ws_config_status


class WeChatWebSocketStatusTest(unittest.TestCase):
    def test_config_status_reports_missing_bot_credentials(self):
        with patch.dict(os.environ, {"WECHAT_CONNECTION_MODE": "websocket"}, clear=True):
            status = wechat_ws_config_status()

        self.assertEqual("websocket", status["mode"])
        self.assertIn("WECHAT_BOT_ID", status["missing"])
        self.assertIn("WECHAT_BOT_SECRET", status["missing"])
        self.assertFalse(status["bot_secret_configured"])

    def test_config_status_masks_bot_id_and_does_not_return_secret(self):
        with patch.dict(os.environ, {
            "WECHAT_CONNECTION_MODE": "websocket",
            "WECHAT_BOT_ID": "aib123456789",
            "WECHAT_BOT_SECRET": "secret-value",
        }, clear=True):
            status = wechat_ws_config_status()

        self.assertEqual([], status["missing"])
        self.assertEqual("aib12345...", status["bot_id_preview"])
        self.assertTrue(status["bot_secret_configured"])
        self.assertNotIn("secret-value", str(status))


if __name__ == "__main__":
    unittest.main()
