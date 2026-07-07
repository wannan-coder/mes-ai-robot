from __future__ import annotations

import unittest

from models.support_diagnosis_models import DiagnosisResponse, Evidence
from services.wechat_output_formatter import WeChatOutputFormatter


class WeChatOutputFormatterTest(unittest.TestCase):
    def test_markdown_is_rendered_as_plain_text(self):
        formatter = WeChatOutputFormatter(max_chunk_chars=1000)
        response = DiagnosisResponse(
            case_id="case-wx",
            summary=(
                "### 根因倾向\n"
                "**顺丰接口超时**，字段 `generateRegisterNo` 需要继续确认。\n\n"
                "| 项 | 值 |\n| --- | --- |\n| 日志 | 未命中 |\n"
                "```sql\nselect * from t\n```"
            ),
            confidence="medium",
            diagnosis_level="probable",
            evidence=[
                Evidence(
                    type="gap",
                    source="LogSearch",
                    summary="日志未命中",
                    content={"reason_code": "log_no_hits"},
                )
            ],
            next_actions=["补充 `traceId/requestId` 后重查日志"],
        )

        text = "\n\n".join(formatter.format_response(response))

        self.assertIn("【根因倾向】", text)
        self.assertIn("顺丰接口超时", text)
        self.assertIn("generateRegisterNo", text)
        self.assertIn("项：日志；值：未命中", text)
        self.assertIn("代码块已省略", text)
        self.assertNotIn("###", text)
        self.assertNotIn("**", text)
        self.assertNotIn("```", text)
        self.assertNotIn("| --- |", text)

    def test_split_blocks_respects_max_chunk_chars(self):
        formatter = WeChatOutputFormatter(max_chunk_chars=200)
        chunks = formatter.split_blocks(["【一】\n" + "a" * 180, "【二】\n" + "b" * 180])

        self.assertEqual(2, len(chunks))
        self.assertTrue(all(len(item) <= 200 for item in chunks))


if __name__ == "__main__":
    unittest.main()
