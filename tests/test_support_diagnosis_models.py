from __future__ import annotations

import unittest

from models.support_diagnosis_models import (
    DiagnosisResponse,
    Evidence,
    InvestigationCase,
    SupportDiagnosisRequest,
)


class SupportDiagnosisModelsTest(unittest.TestCase):
    def test_options_default_to_safe_values(self):
        request = SupportDiagnosisRequest(message="报错")
        self.assertFalse(request.options.allow_sql)
        self.assertFalse(request.options.allow_log_search)
        self.assertFalse(request.options.allow_deep_investigation)

    def test_investigation_case_defaults(self):
        case = InvestigationCase(user_input="hello")
        self.assertEqual("created", case.stage)
        self.assertEqual("low", case.confidence)
        self.assertTrue(case.case_id.startswith("case-"))

    def test_response_serializes_evidence(self):
        evidence = Evidence(type="gap", source="test", summary="missing")
        response = DiagnosisResponse(case_id="case-1", summary="s", evidence=[evidence], missing_slots=["time_window"])
        dumped = response.model_dump()
        self.assertEqual("gap", dumped["evidence"][0]["type"])
        self.assertIn("time_window", dumped["missing_slots"])


if __name__ == "__main__":
    unittest.main()
