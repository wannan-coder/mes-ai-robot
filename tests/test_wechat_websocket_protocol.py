from __future__ import annotations

import json
import unittest

from models.wechat_ws_models import WSCallbackType
from services.wechat_websocket import WeChatWebSocketService


class FakeSocket:
    def __init__(self, recv_messages: list[dict] | None = None) -> None:
        self.open = True
        self.sent: list[str] = []
        self.recv_messages = list(recv_messages or [])

    async def send(self, payload: str) -> None:
        self.sent.append(payload)

    async def recv(self) -> str:
        if self.recv_messages:
            return json.dumps(self.recv_messages.pop(0), ensure_ascii=False)
        return json.dumps({"errcode": 0, "errmsg": "ok"})


class WeChatWebSocketProtocolTest(unittest.IsolatedAsyncioTestCase):
    async def test_subscribe_uses_official_command_payload(self):
        service = WeChatWebSocketService()
        service.ws_config.bot_id = "bot-1"
        service.ws_config.bot_secret = "secret-1"
        service._ws = FakeSocket([{"headers": {"req_id": "req-sub"}, "errcode": 0, "errmsg": "ok"}])

        await service._subscribe()

        payload = json.loads(service._ws.sent[0])
        self.assertEqual("aibot_subscribe", payload["cmd"])
        self.assertEqual("bot-1", payload["body"]["bot_id"])
        self.assertEqual("secret-1", payload["body"]["secret"])
        self.assertIn("req_id", payload["headers"])

    async def test_send_stream_chunk_uses_callback_req_id_and_stream_body(self):
        service = WeChatWebSocketService()
        service._ws = FakeSocket()

        ok = await service.send_stream_chunk(
            req_id="req-1",
            stream_id="stream-1",
            content="正在诊断...",
            seq=1,
            finish=False,
        )

        self.assertTrue(ok)
        payload = json.loads(service._ws.sent[0])
        self.assertEqual("aibot_respond_msg", payload["cmd"])
        self.assertEqual("req-1", payload["headers"]["req_id"])
        self.assertEqual("stream", payload["body"]["msgtype"])
        self.assertEqual("stream-1", payload["body"]["stream"]["id"])
        self.assertFalse(payload["body"]["stream"]["finish"])
        self.assertEqual("正在诊断...", payload["body"]["stream"]["content"])

    async def test_send_markdown_response_uses_official_markdown_body(self):
        service = WeChatWebSocketService()
        service._ws = FakeSocket()

        ok = await service.send_markdown_response(req_id="req-1", content="## 诊断结论\nok")

        self.assertTrue(ok)
        payload = json.loads(service._ws.sent[0])
        self.assertEqual("aibot_respond_msg", payload["cmd"])
        self.assertEqual("req-1", payload["headers"]["req_id"])
        self.assertEqual("markdown", payload["body"]["msgtype"])
        self.assertEqual("## 诊断结论\nok", payload["body"]["markdown"]["content"])

    async def test_official_message_callback_maps_to_internal_model(self):
        service = WeChatWebSocketService()
        service.ws_config.bot_id = "bot-1"
        received = []

        async def on_user_message(message):
            received.append(message)

        service.set_callbacks(on_user_message=on_user_message)

        raw = json.dumps({
            "cmd": "aibot_msg_callback",
            "headers": {"req_id": "req-1"},
            "body": {
                "msgid": "msg-1",
                "aibotid": "bot-1",
                "chatid": "chat-1",
                "chattype": "group",
                "from": {"userid": "user-1"},
                "msgtype": "text",
                "text": {"content": "@机器人 hello"},
            },
        }, ensure_ascii=False)

        await service._handle_message(raw)

        self.assertEqual(1, len(received))
        message = received[0]
        self.assertEqual(WSCallbackType.MESSAGE, message.callback_type)
        self.assertEqual("req-1", message.req_id)
        self.assertEqual("msg-1", message.stream_id)
        self.assertEqual("user-1", message.user_id)
        self.assertEqual("hello", message.content)
        self.assertIn("bot-1", message.mentioned_list)


if __name__ == "__main__":
    unittest.main()
