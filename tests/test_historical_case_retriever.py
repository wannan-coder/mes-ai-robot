from __future__ import annotations

import unittest

from models.support_diagnosis_models import InvestigationCase
from services.historical_case_service import HistoricalCaseRetriever


class HistoricalCaseRetrieverTest(unittest.TestCase):
    def test_retrieves_den_26993_case(self):
        case = InvestigationCase(user_input="Data too long for column clinical_situation")
        evidence = HistoricalCaseRetriever().retrieve(case)
        self.assertTrue(evidence)
        self.assertEqual("historical_case", evidence[0].type)
        self.assertEqual("DEN-26993", evidence[0].source)

    def test_unrelated_message_has_no_hit(self):
        case = InvestigationCase(user_input="查询物流快递签收状态")
        evidence = HistoricalCaseRetriever().retrieve(case)
        self.assertEqual([], evidence)


if __name__ == "__main__":
    unittest.main()
