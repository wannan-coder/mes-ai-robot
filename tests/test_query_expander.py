from __future__ import annotations

import unittest

from models.support_diagnosis_models import SupportDiagnosisRequest
from services.case_builder import CaseBuilder
from services.query_expander import StructuredQueryExpander


class FakeExpansionClient:
    configured = True

    async def complete(self, messages):
        return """
        {
          "keywords": ["Read timed out", "select * from table", "{\\"bool\\": {\\"must\\": []}}"],
          "service_aliases": ["applog_ares-api"],
          "external_services": ["顺丰"],
          "problem_families": ["external_api_timeout", "database_error"],
          "api_names": ["generateRegisterNo"],
          "es_dsl": {"query": {"match_all": {}}}
        }
        """


class StructuredQueryExpanderTest(unittest.IsolatedAsyncioTestCase):
    async def test_expands_only_whitelisted_safe_json_fields(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(
            message="最近半小时 ares-api generateRegisterNo 调物流接口 timeout"
        ))
        expander = StructuredQueryExpander(client=FakeExpansionClient())

        expanded = await expander.expand_case(case)

        self.assertEqual("顺丰", expanded.entities["external_service"])
        self.assertEqual("external_api_timeout", expanded.entities["problem_family"])
        self.assertTrue(any(item.value == "Read timed out" and item.source == "llm" for item in expanded.clues.error_keywords))
        self.assertTrue(any(item.value == "applog_ares-api" for item in expanded.clues.service_candidates))
        values = [item.value for item in expanded.clues.raw_terms]
        self.assertIn("顺丰", values)
        self.assertNotIn("select * from table", values)
        self.assertFalse(any("bool" in value for value in values))

    async def test_skips_when_rules_already_have_external_timeout_shape(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(
            message="最近半小时 ares-api generateRegisterNo 调顺丰接口超时"
        ))
        expander = StructuredQueryExpander(client=FakeExpansionClient())

        expanded = await expander.expand_case(case)

        self.assertEqual("顺丰", expanded.entities["external_service"])
        self.assertEqual("external_api_timeout", expanded.entities["problem_family"])
        self.assertFalse(any(item.source == "llm" for item in expanded.clues.raw_terms))

    async def test_disabled_expander_is_not_configured(self):
        expander = StructuredQueryExpander(client=FakeExpansionClient(), enabled=False)

        self.assertFalse(expander.configured)


if __name__ == "__main__":
    unittest.main()
