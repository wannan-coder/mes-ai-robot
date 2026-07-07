from __future__ import annotations

import unittest

from models.support_diagnosis_models import Evidence, InvestigationCase
from services.evidence_bundle import EvidenceBundleBuilder
from services.llm_summarizer import EvidenceLlmSummarizer


class FakeChatClient:
    def __init__(self):
        self.messages = []

    async def complete(self, messages):
        self.messages = messages
        return "疑似字段长度超限，建议结合日志 trace 和 Houyi 查询结果复核。"


class EvidenceLlmSummarizerTest(unittest.IsolatedAsyncioTestCase):
    async def test_summarizes_evidence_without_exposing_raw_secrets(self):
        client = FakeChatClient()
        case = InvestigationCase(
            user_input="患者提交报错",
            evidence=[Evidence(type="log", source="LogSearch", summary="Found log", content={"token": "secret-value"})],
        )

        summary = await EvidenceLlmSummarizer(client=client).summarize(case)

        self.assertIn("字段长度", summary)
        prompt_text = str(client.messages)
        self.assertNotIn("secret-value", prompt_text)
        self.assertIn("Found log", prompt_text)
        self.assertIn("EvidenceBundle", prompt_text)
        self.assertIn("current_case.authoritative_entities", prompt_text)

    async def test_summary_uses_bundle_with_historical_guardrails(self):
        client = FakeChatClient()
        case = InvestigationCase(
            user_input="今天上午 patientId:4 报错",
            entities={"patient_id": "4"},
            evidence=[
                Evidence(
                    type="historical_case",
                    source="DiagnosisMemory",
                    summary="Similar historical diagnosis case found: case-old",
                    content={"historical_only": True, "root_cause_pattern": "patientId:1 字段超限"},
                )
            ],
        )

        bundle = EvidenceBundleBuilder().build(case)
        await EvidenceLlmSummarizer(client=client).summarize_bundle(bundle)

        prompt_text = str(client.messages)
        self.assertIn("historical_only", prompt_text)
        self.assertIn("historical_evidence", prompt_text)
        self.assertIn("diagnosis_level", prompt_text)
        self.assertIn("probable", prompt_text)
        self.assertNotIn("patientId:1", prompt_text)
        self.assertIn("历史业务ID已脱敏", prompt_text)
        self.assertIn("不得声称日志已验证", prompt_text)

    async def test_compact_bundle_keeps_gap_reason_codes(self):
        client = FakeChatClient()
        case = InvestigationCase(
            user_input="ares-api timeout",
            evidence=[
                Evidence(type="gap", source="LogSearch", summary="failed", content={"reason_code": "log_query_failed"}),
                Evidence(type="gap", source="LogSearch", summary="no hits", content={"reason_code": "log_no_hits"}),
                Evidence(type="gap", source="Houyi", summary="not applicable", content={"reason_code": "sql_template_not_applicable"}),
            ],
        )

        await EvidenceLlmSummarizer(client=client).summarize(case)

        prompt_text = str(client.messages)
        self.assertIn("log_query_failed", prompt_text)
        self.assertIn("log_no_hits", prompt_text)
        self.assertIn("sql_template_not_applicable", prompt_text)
        self.assertIn("不能写成“日志未命中”", prompt_text)
        self.assertIn("evidence_grade_reasons", prompt_text)
        self.assertIn("insufficient", prompt_text)

    async def test_probable_prompt_forbids_confirmed_root_cause(self):
        client = FakeChatClient()
        case = InvestigationCase(
            user_input="今天上午 patientId:4 Data too long clinical_situation",
            evidence=[
                Evidence(type="graph", source="Graphify", summary="candidate"),
                Evidence(type="historical_case", source="DEN-26993", summary="similar"),
                Evidence(type="gap", source="LogSearch", summary="no hits", content={"reason_code": "log_no_hits"}),
                Evidence(type="gap", source="Houyi", summary="auth failed", content={"reason_code": "sql_auth_failed"}),
            ],
        )

        await EvidenceLlmSummarizer(client=client).summarize(case)

        prompt_text = str(client.messages)
        self.assertIn("probable", prompt_text)
        self.assertIn("sql_auth_failed", prompt_text)
        self.assertIn("禁止使用“已确认根因”", prompt_text)


if __name__ == "__main__":
    unittest.main()
