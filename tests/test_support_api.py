from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.support import router
from fastapi import FastAPI
from models.support_diagnosis_models import DiagnosisResponse


class SupportApiTest(unittest.TestCase):
    def test_diagnose_response_shape(self):
        app = FastAPI()
        app.include_router(router)

        async def fake_diagnose(self, request):
            return DiagnosisResponse(case_id="case-api", summary="ok", confidence="low", missing_slots=["time_window"])

        with patch("agents.support_diagnosis.SupportDiagnosisAgent.diagnose", fake_diagnose):
            response = TestClient(app).post("/api/support/diagnose", json={"message": "报错"})
        self.assertEqual(200, response.status_code)
        data = response.json()
        self.assertEqual("case-api", data["case_id"])
        self.assertIn("time_window", data["missing_slots"])


if __name__ == "__main__":
    unittest.main()
