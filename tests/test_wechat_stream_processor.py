from __future__ import annotations

import os
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from models.support_diagnosis_models import DiagnosisResponse, DiagnosisStreamEvent, Evidence
from models.wechat_models import UserRole, UserRoleInfo
from models.wechat_ws_models import WSCallbackType, WSMessageCallback
from services.wechat_output_formatter import WeChatOutputFormatter
from tasks.wechat_stream_processor import WeChatStreamProcessor


class FakeWebSocketService:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.markdown_should_fail = False

    async def send_stream_chunk(self, req_id: str, stream_id: str, content: str, seq: int, finish: bool = False) -> bool:
        self.sent.append({
            "kind": "stream",
            "req_id": req_id,
            "stream_id": stream_id,
            "content": content,
            "seq": seq,
            "finish": finish,
        })
        return True

    async def send_complete_response(self, req_id: str, stream_id: str, content: str) -> bool:
        self.sent.append({"kind": "stream", "req_id": req_id, "stream_id": stream_id, "content": content, "seq": 1, "finish": True})
        return True

    async def send_markdown_response(self, req_id: str, content: str) -> bool:
        if self.markdown_should_fail:
            return False
        self.sent.append({"kind": "markdown", "req_id": req_id, "content": content, "finish": True})
        return True


class FakeRoleService:
    async def get_user_role(self, wechat_user_id: str) -> UserRoleInfo:
        now = datetime.now()
        return UserRoleInfo(
            user_id=f"wechat_{wechat_user_id}",
            wechat_user_id=wechat_user_id,
            role=UserRole.OTHER,
            cached_at=now,
            expires_at=now + timedelta(hours=1),
        )


class FakeDiagnosisRuntime:
    def __init__(self) -> None:
        self.requests = []

    async def run_stream(self, request):
        self.requests.append(request)
        yield DiagnosisStreamEvent(event="started", title="开始诊断", status="running", message="start")
        yield DiagnosisStreamEvent(event="step", step="case_build", title="线索抽取", status="done", message="线索抽取完成")
        yield DiagnosisStreamEvent(
            event="final",
            title="诊断完成",
            status="done",
            data=DiagnosisResponse(
                case_id="case-wx",
                summary="### 根因倾向\n**接口超时**",
                confidence="medium",
                diagnosis_level="probable",
                evidence=[Evidence(type="gap", source="LogSearch", summary="日志未命中", content={"reason_code": "log_no_hits"})],
                next_actions=["补充 traceId/requestId"],
            ).model_dump(),
        )


def message(**kwargs) -> WSMessageCallback:
    base = {
        "callback_type": WSCallbackType.MESSAGE,
        "bot_id": "bot",
        "user_id": "user-1",
        "chat_type": "single",
        "msg_id": "msg-1",
        "req_id": "req-1",
        "stream_id": "msg-1",
        "content": "最近半小时 ares-api generateRegisterNo 调顺丰接口超时",
    }
    base.update(kwargs)
    return WSMessageCallback(**base)


class WeChatStreamProcessorTest(unittest.IsolatedAsyncioTestCase):
    async def test_single_chat_routes_to_support_diagnosis_and_finishes(self):
        ws = FakeWebSocketService()
        runtime = FakeDiagnosisRuntime()
        processor = WeChatStreamProcessor(
            ws,
            role_service=FakeRoleService(),
            diagnosis_runtime_factory=lambda: runtime,
            formatter=WeChatOutputFormatter(max_chunk_chars=1000, send_progress=True),
        )

        await processor.handle_user_message(message())

        self.assertEqual(1, len(runtime.requests))
        request = runtime.requests[0]
        self.assertEqual("wechat_ws", request.source)
        self.assertTrue(request.options.allow_sql)
        self.assertTrue(request.options.allow_log_search)
        stream_items = [item for item in ws.sent if item["kind"] == "stream"]
        markdown_items = [item for item in ws.sent if item["kind"] == "markdown"]
        self.assertGreaterEqual(len(stream_items), 2)
        self.assertEqual([item["seq"] for item in stream_items], list(range(1, len(stream_items) + 1)))
        self.assertTrue(stream_items[-1]["finish"])
        self.assertIn("【诊断过程】", stream_items[-1]["content"])
        self.assertIn("线索抽取完成", stream_items[-1]["content"])
        self.assertEqual(1, len(markdown_items))
        self.assertIn("## 诊断结论", markdown_items[-1]["content"])
        self.assertIn("## 判断状态", markdown_items[-1]["content"])
        self.assertIn("初步判断，待日志或数据库验证", markdown_items[-1]["content"])
        self.assertIn("## 证据缺口", markdown_items[-1]["content"])
        self.assertNotIn("probable", markdown_items[-1]["content"])
        self.assertNotIn("log_no_hits", markdown_items[-1]["content"])

    async def test_markdown_failure_falls_back_to_plain_stream(self):
        ws = FakeWebSocketService()
        ws.markdown_should_fail = True
        runtime = FakeDiagnosisRuntime()
        processor = WeChatStreamProcessor(
            ws,
            role_service=FakeRoleService(),
            diagnosis_runtime_factory=lambda: runtime,
            formatter=WeChatOutputFormatter(max_chunk_chars=1000, send_progress=True),
        )

        await processor.handle_user_message(message())

        self.assertFalse(any(item["kind"] == "markdown" for item in ws.sent))
        self.assertTrue(ws.sent[-1]["finish"])
        self.assertIn("【判断状态】", ws.sent[-1]["content"])
        self.assertIn("日志未命中", ws.sent[-1]["content"])

    async def test_group_message_without_mention_is_ignored(self):
        ws = FakeWebSocketService()
        runtime = FakeDiagnosisRuntime()
        processor = WeChatStreamProcessor(
            ws,
            role_service=FakeRoleService(),
            diagnosis_runtime_factory=lambda: runtime,
            formatter=WeChatOutputFormatter(send_progress=False),
        )

        await processor.handle_user_message(message(chat_type="group", chat_id="chat-1", mentioned_list=[]))

        self.assertEqual([], runtime.requests)
        self.assertEqual([], ws.sent)

    async def test_group_message_with_bot_mention_is_processed(self):
        ws = FakeWebSocketService()
        runtime = FakeDiagnosisRuntime()
        with patch.dict(os.environ, {"WECHAT_BOT_ID": "bot-1"}):
            processor = WeChatStreamProcessor(
                ws,
                role_service=FakeRoleService(),
                diagnosis_runtime_factory=lambda: runtime,
                formatter=WeChatOutputFormatter(send_progress=False),
            )

            await processor.handle_user_message(message(chat_type="group", chat_id="chat-1", mentioned_list=["bot-1"]))

        self.assertEqual(1, len(runtime.requests))
        self.assertTrue(ws.sent[-1]["finish"])

    async def test_env_can_disable_sql_and_log_search(self):
        ws = FakeWebSocketService()
        runtime = FakeDiagnosisRuntime()
        with patch.dict(os.environ, {"WECHAT_SUPPORT_ALLOW_SQL": "false", "WECHAT_SUPPORT_ALLOW_LOG_SEARCH": "false"}):
            processor = WeChatStreamProcessor(
                ws,
                role_service=FakeRoleService(),
                diagnosis_runtime_factory=lambda: runtime,
                formatter=WeChatOutputFormatter(send_progress=False),
            )
            await processor.handle_user_message(message())

        request = runtime.requests[0]
        self.assertFalse(request.options.allow_sql)
        self.assertFalse(request.options.allow_log_search)


if __name__ == "__main__":
    unittest.main()
