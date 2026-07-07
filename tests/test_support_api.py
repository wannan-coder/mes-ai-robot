from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.support import router
from fastapi import FastAPI
from models.support_diagnosis_models import DiagnosisReport, DiagnosisResponse


class SupportApiTest(unittest.TestCase):
    def test_diagnose_response_shape(self):
        app = FastAPI()
        app.include_router(router)

        async def fake_diagnose(self, request):
            return DiagnosisResponse(
                case_id="case-api",
                summary="ok",
                confidence="low",
                missing_slots=["time_window"],
                report=DiagnosisReport(conclusion="ok", status="线索不足"),
            )

        with patch("agents.support_diagnosis.SupportDiagnosisAgent.diagnose", fake_diagnose):
            response = TestClient(app).post("/api/support/diagnose", json={"message": "报错"})
        self.assertEqual(200, response.status_code)
        data = response.json()
        self.assertEqual("case-api", data["case_id"])
        self.assertEqual("insufficient", data["diagnosis_level"])
        self.assertIn("time_window", data["missing_slots"])
        self.assertEqual("ok", data["report"]["conclusion"])

    def test_diagnose_health_does_not_expose_secrets(self):
        app = FastAPI()
        app.include_router(router)

        response = TestClient(app).get("/api/support/diagnose/health")

        self.assertEqual(200, response.status_code)
        data = response.json()
        self.assertIn("graphify", data)
        self.assertFalse(data["security_defaults"]["secrets_exposed"])
        raw = json.dumps(data).lower()
        self.assertNotIn("cookie", raw)
        self.assertNotIn("token", raw)


if __name__ == "__main__":
    unittest.main()
