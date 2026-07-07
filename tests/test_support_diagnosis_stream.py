from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.support import encode_sse, router
from models.support_diagnosis_models import DiagnosisStreamEvent


class FakeStreamRuntime:
    async def run_stream(self, request):
        yield DiagnosisStreamEvent(event="started", title="开始诊断", status="running", message="start")
        yield DiagnosisStreamEvent(event="step", step="case_build", title="线索抽取", status="done", message="done")
        yield DiagnosisStreamEvent(
            event="final",
            title="诊断完成",
            status="done",
            data={
                "case_id": "case-stream",
                "summary": "ok",
                "diagnosis_level": "probable",
                "report": {"conclusion": "ok", "status": "初步判断"},
            },
        )


class ErrorStreamRuntime:
    async def run_stream(self, request):
        yield DiagnosisStreamEvent(event="error", title="诊断失败", status="failed", message="boom")


class SupportDiagnosisStreamTest(unittest.TestCase):
    def _client(self):
        app = FastAPI()
        app.include_router(router)
        return TestClient(app)

    def test_encode_sse_formats_event_and_data(self):
        text = encode_sse(DiagnosisStreamEvent(event="step", step="case_build", message="ok"))

        self.assertTrue(text.startswith("event: step\n"))
        self.assertIn('"step":"case_build"', text)
        self.assertTrue(text.endswith("\n\n"))

    def test_stream_endpoint_returns_sse_events(self):
        with patch("api.support.DiagnosisRuntimeGraph", return_value=FakeStreamRuntime()):
            response = self._client().post("/api/support/diagnose/stream", json={"message": "今天上午 timeout"})

        self.assertEqual(200, response.status_code)
        self.assertIn("text/event-stream", response.headers["content-type"])
        self.assertIn("event: started", response.text)
        self.assertIn("event: step", response.text)
        self.assertIn("event: final", response.text)
        self.assertIn("case-stream", response.text)
        self.assertIn("diagnosis_level", response.text)
        self.assertIn('"report"', response.text)

    def test_stream_endpoint_can_return_error_event(self):
        with patch("api.support.DiagnosisRuntimeGraph", return_value=ErrorStreamRuntime()):
            response = self._client().post("/api/support/diagnose/stream", json={"message": "今天上午 timeout"})

        self.assertEqual(200, response.status_code)
        self.assertIn("event: error", response.text)
        self.assertIn("boom", response.text)


if __name__ == "__main__":
    unittest.main()
