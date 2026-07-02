from __future__ import annotations

import unittest

from models.support_diagnosis_models import SupportDiagnosisRequest
from services.case_builder import CaseBuilder


class CaseBuilderTest(unittest.TestCase):
    def test_extracts_den_26993_like_clues(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(
            message="患者许欢 patientId=54748 今天上午提交重启订单报错，提示 Data too long for column clinical_situation"
        ))
        self.assertEqual("54748", case.entities["patient_id"])
        self.assertIn("clinical_situation", case.entities.get("field", ""))
        self.assertIn("Data too long", case.entities.get("error_type", ""))
        self.assertNotIn("business_anchor", case.missing_slots)

    def test_missing_slots_for_sparse_message(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(message="线上好像有点问题"))
        self.assertIn("time_window", case.missing_slots)
        self.assertIn("business_anchor", case.missing_slots)
        self.assertEqual("ask_user", case.next_action)


if __name__ == "__main__":
    unittest.main()
