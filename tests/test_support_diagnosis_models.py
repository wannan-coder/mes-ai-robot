from __future__ import annotations

import unittest

from models.support_diagnosis_models import (
    ClueValue,
    DiagnosisResponse,
    Evidence,
    ExtractedClues,
    InvestigationCase,
    SupportDiagnosisRequest,
    TimeWindow,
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

    def test_case_serializes_structured_clues_without_breaking_entities(self):
        case = InvestigationCase(
            user_input="patientId:4",
            entities={"patient_id": "4"},
            clues=ExtractedClues(
                time_window=TimeWindow(raw="今天上午", confidence="high"),
                patient_id=ClueValue(value="4", source="rule", confidence="high"),
            ),
        )

        dumped = case.model_dump()
        self.assertEqual("4", dumped["entities"]["patient_id"])
        self.assertEqual("4", dumped["clues"]["patient_id"]["value"])


if __name__ == "__main__":
    unittest.main()
