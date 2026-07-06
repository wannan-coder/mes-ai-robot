from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from models.support_diagnosis_models import DiagnosisResponse, Evidence, InvestigationCase
from services.diagnosis_store import DiagnosisStore


class DiagnosisStoreTest(unittest.TestCase):
    def test_save_and_read_case_evidence_and_tool_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = DiagnosisStore(Path(tmp) / "diagnosis.db")
            case = InvestigationCase(user_input="today patientId=1 Data too long", entities={"patient_id": "1"})
            evidence = [Evidence(type="historical_case", source="DEN-1", summary="matched", content={"k": "v"})]
            response = DiagnosisResponse(case_id=case.case_id, summary="ok", evidence=evidence)

            store.save_case(case, response)
            store.save_evidence(case.case_id, evidence)
            store.save_tool_call("houyimcp.query_sql", allowed=True, success=True, duration_ms=12, case_id=case.case_id)

            saved = store.get_case(case.case_id)
            self.assertIsNotNone(saved)
            self.assertEqual(case.case_id, saved["case_id"])
            self.assertEqual("1", saved["entities"]["patient_id"])
            self.assertEqual(1, len(saved["evidence"]))
            self.assertEqual("matched", saved["evidence"][0]["summary"])
            self.assertEqual(1, len(store.find_recent_cases()))



    def test_search_similar_cases_returns_scored_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = DiagnosisStore(Path(tmp) / "diagnosis.db")
            matched = InvestigationCase(
                case_id="case-matched",
                user_input="patientId=1 Data too long clinical_situation",
                symptom="restart order failed",
                entities={"patient_id": "1", "field": "clinical_situation"},
            )
            unrelated = InvestigationCase(case_id="case-other", user_input="timeout while syncing", entities={"order_id": "9"})
            store.save_case(matched, DiagnosisResponse(case_id=matched.case_id, summary="clinical_situation too long"))
            store.save_case(unrelated, DiagnosisResponse(case_id=unrelated.case_id, summary="timeout"))

            results = store.search_similar_cases("Data too long", {"field": "clinical_situation"}, limit=3)

            self.assertEqual("case-matched", results[0]["case_id"])
            self.assertIn("user_input", results[0]["matched_fields"])
            self.assertGreater(results[0]["score"], 0)

    def test_search_similar_cases_does_not_match_old_response_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = DiagnosisStore(Path(tmp) / "diagnosis.db")
            old_response_only = InvestigationCase(
                case_id="case-response-only",
                user_input="patientId=1 timeout",
                symptom="timeout",
                entities={"patient_id": "1"},
            )
            response = DiagnosisResponse(
                case_id=old_response_only.case_id,
                summary="用户 patientId:4 Data too long clinical_situation",
            )
            store.save_case(old_response_only, response)

            results = store.search_similar_cases("Data too long", {"field": "clinical_situation"}, limit=3)

            self.assertEqual([], results)

    def test_timeout_does_not_match_data_too_long_case(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = DiagnosisStore(Path(tmp) / "diagnosis.db")
            data_case = InvestigationCase(
                case_id="case-data",
                user_input="patientId=1 Data too long clinical_situation",
                entities={"field": "clinical_situation"},
            )
            timeout_case = InvestigationCase(
                case_id="case-timeout",
                user_input="ares-api generateRegisterNo timeout threshold",
                entities={"service": "ares-api", "error_type": "timeout"},
            )
            store.save_case(data_case, DiagnosisResponse(case_id=data_case.case_id, summary="field too long"))
            store.save_case(timeout_case, DiagnosisResponse(case_id=timeout_case.case_id, summary="timeout"))

            results = store.search_similar_cases("ares-api timeout", {"error_type": "timeout"}, limit=3)

            self.assertEqual(["case-timeout"], [item["case_id"] for item in results])

    def test_low_signal_tokens_do_not_match_by_themselves(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = DiagnosisStore(Path(tmp) / "diagnosis.db")
            old_case = InvestigationCase(case_id="case-old", user_input="今天上午 报错 失败", entities={})
            store.save_case(old_case, DiagnosisResponse(case_id=old_case.case_id, summary="old"))

            results = store.search_similar_cases("今天上午 报错", {}, limit=3)

            self.assertEqual([], results)

if __name__ == "__main__":
    unittest.main()
