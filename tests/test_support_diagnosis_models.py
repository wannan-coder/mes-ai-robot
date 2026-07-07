from __future__ import annotations

import unittest

from pydantic import ValidationError

from models.support_diagnosis_models import (
    ClueValue,
    DiagnosisResponse,
    DiagnosisReport,
    DiagnosisStreamEvent,
    Evidence,
    ExtractedClues,
    InvestigationCase,
    LogSearchPlan,
    ReportItem,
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
        self.assertEqual("insufficient", dumped["diagnosis_level"])
        self.assertEqual("", dumped["evidence_grade"])

    def test_response_accepts_diagnosis_level(self):
        response = DiagnosisResponse(
            case_id="case-1",
            summary="s",
            diagnosis_level="verified",
            evidence_grade="sql_success",
        )

        self.assertEqual("verified", response.diagnosis_level)
        self.assertEqual("sql_success", response.evidence_grade)

    def test_diagnosis_report_defaults_and_response_serialization(self):
        report = DiagnosisReport(conclusion="ok", verified_evidence=[ReportItem(title="日志", detail="命中")])
        response = DiagnosisResponse(case_id="case-1", summary="s", report=report)
        dumped = response.model_dump()

        self.assertEqual("技术支持诊断报告", report.title)
        self.assertEqual([], report.historical_references)
        self.assertEqual("ok", dumped["report"]["conclusion"])
        self.assertEqual("日志", dumped["report"]["verified_evidence"][0]["title"])

    def test_response_report_is_optional(self):
        response = DiagnosisResponse(case_id="case-1", summary="s")

        self.assertIsNone(response.report)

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

    def test_extracted_clues_new_fields_default_to_empty_lists(self):
        clues = ExtractedClues()

        self.assertEqual([], clues.api_names)
        self.assertEqual([], clues.raw_terms)
        self.assertEqual([], clues.service_candidates)
        self.assertEqual([], clues.external_services)
        self.assertEqual([], clues.problem_families)

    def test_log_search_plan_accepts_service_api_mode(self):
        plan = LogSearchPlan(
            mode="service_api_keyword",
            service="ares-api",
            api_names=["generateRegisterNo"],
            keywords=["timeout"],
            search_fields=["rest_message"],
        )

        dumped = plan.model_dump()
        self.assertEqual("service_api_keyword", dumped["mode"])
        self.assertEqual(["generateRegisterNo"], dumped["api_names"])
        self.assertEqual([], dumped["nested_paths"])

    def test_log_search_plan_accepts_fallback_modes(self):
        for mode in ("service_variant_keyword", "api_keyword", "external_service_keyword", "expanded_keyword_time"):
            plan = LogSearchPlan(mode=mode, keywords=["timeout"])
            self.assertEqual(mode, plan.mode)

    def test_stream_event_defaults_and_final_payload(self):
        event = DiagnosisStreamEvent(event="step", step="case_build", title="线索抽取", status="running")
        self.assertEqual({}, event.data)
        self.assertEqual("case_build", event.step)

        response = DiagnosisResponse(case_id="case-1", summary="ok")
        final = DiagnosisStreamEvent(event="final", status="done", data=response.model_dump())
        self.assertEqual("case-1", final.data["case_id"])

    def test_stream_event_rejects_invalid_values(self):
        with self.assertRaises(ValidationError):
            DiagnosisStreamEvent(event="unknown")
        with self.assertRaises(ValidationError):
            DiagnosisStreamEvent(event="step", status="unknown")


if __name__ == "__main__":
    unittest.main()
