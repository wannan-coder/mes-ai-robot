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


if __name__ == "__main__":
    unittest.main()
