from __future__ import annotations

import unittest

from models.support_diagnosis_models import DiagnosisReport, DiagnosisResponse, Evidence, ReportItem
from services.wechat_output_formatter import WeChatOutputFormatter


class WeChatOutputFormatterTest(unittest.TestCase):
    def test_report_is_used_before_legacy_formatter(self):
        formatter = WeChatOutputFormatter(max_chunk_chars=2000)
        response = DiagnosisResponse(
            case_id="case-wx",
            summary="Found 4 diagnostic log hits",
            diagnosis_level="verified",
            report=DiagnosisReport(
                conclusion="日志已命中 4 条与当前问题相关的记录。",
                status="已验证",
                verified_evidence=[ReportItem(title="日志：命中 4 条相关记录", detail="日志1：时间=2026-07-07，摘要=timeout")],
                historical_references=[ReportItem(title="DEN-26993：医生提交重启订单报错", detail="根因模式：字段超长\n临时处理：缩短文本")],
                immediate_actions=["先查看命中日志中的异常栈"],
                verification_steps=["按 traceId/requestId 追踪调用链"],
                long_term_fixes=["检查 HTTP client 超时配置"],
                evidence_gaps=["Houyi 暂未形成数据库验证证据"],
            ),
        )

        plain = "\n\n".join(formatter.format_response(response))
        markdown = formatter.format_markdown_response(response)

        self.assertIn("【诊断结论】", plain)
        self.assertIn("日志已命中 4 条", plain)
        self.assertIn("DEN-26993", plain)
        self.assertIn("缩短文本", plain)
        self.assertIn("HTTP client", plain)
        self.assertIn("## 已验证证据", markdown)
        self.assertNotIn("Found 4 diagnostic log hits", plain)
        self.assertNotIn("Found 4 diagnostic log hits", markdown)

    def test_markdown_is_rendered_as_plain_text_without_internal_codes(self):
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
            evidence_grade="graph_candidates_found, log_no_hits",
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
        self.assertIn("初步判断，待日志或数据库验证", text)
        self.assertIn("日志未命中", text)
        self.assertNotIn("probable", text)
        self.assertNotIn("log_no_hits", text)
        self.assertNotIn("graph_candidates_found", text)
        self.assertNotIn("###", text)
        self.assertNotIn("**", text)
        self.assertNotIn("```", text)
        self.assertNotIn("| --- |", text)

    def test_markdown_response_uses_human_readable_evidence_sections(self):
        formatter = WeChatOutputFormatter(max_chunk_chars=1000)
        response = DiagnosisResponse(
            case_id="case-wx",
            summary="根因倾向：clinical_situation 字段相关保存失败",
            confidence="medium",
            diagnosis_level="probable",
            evidence_grade="historical_case_matched, graph_candidates_found, log_no_hits, sql_template_not_applicable",
            evidence=[
                Evidence(type="historical_case", source="DiagnosisMemory", summary="历史案例 patientId:1 字段超限"),
                Evidence(type="graph", source="Graphify", summary="Graphify located candidates"),
                Evidence(type="gap", source="LogSearch", summary="Log query returned no hits", content={"reason_code": "log_no_hits"}),
                Evidence(type="gap", source="Houyi", summary="No matching Houyi template", content={"reason_code": "sql_template_not_applicable"}),
            ],
            next_actions=["补充 traceId/requestId 后重查日志"],
        )

        text = formatter.format_markdown_response(response)

        self.assertIn("## 诊断结论", text)
        self.assertIn("## 判断状态", text)
        self.assertIn("初步判断，待日志或数据库验证", text)
        self.assertIn("历史相似案例", text)
        self.assertIn("代码图谱", text)
        self.assertIn("日志未命中", text)
        self.assertIn("缺少可确认业务锚点", text)
        self.assertNotIn("probable", text)
        self.assertNotIn("medium", text)
        self.assertNotIn("graph_candidates_found", text)
        self.assertNotIn("sql_template_not_applicable", text)

    def test_markdown_response_shows_log_hit_details_and_hides_internal_gaps(self):
        formatter = WeChatOutputFormatter(max_chunk_chars=2000)
        response = DiagnosisResponse(
            case_id="case-wx",
            summary="Found 2 diagnostic log hits",
            confidence="medium",
            diagnosis_level="verified",
            evidence_grade="log_success",
            evidence=[
                Evidence(
                    type="log",
                    source="LogSearch",
                    summary="Found 2 diagnostic log hits",
                    content={
                        "reason_code": "log_success",
                        "diagnostic_scope": "log_error_match",
                        "attempts": [
                            {
                                "mode": "service_api_keyword",
                                "time_window": {"raw": "最近半小时"},
                                "service": "ares-api",
                                "trace_id": "",
                                "request_id": "",
                                "keywords": ["generateRegisterNo", "超时", "顺丰"],
                                "hit_count": 2,
                            }
                        ],
                        "hits": [
                            {
                                "timestamp": "2026-07-07T16:10:00",
                                "service": "ares-api",
                                "trace_id": "trace-1",
                                "message": "generateRegisterNo call SFExpress Read timed out after 10000ms",
                            },
                            {
                                "timestamp": "2026-07-07T16:11:00",
                                "service": "ares-api",
                                "message": "顺丰接口超时",
                            },
                        ],
                    },
                ),
                Evidence(
                    type="graph",
                    source="Graphify",
                    summary="Graphify located candidates",
                    content={"modules": [{"path": "service/ShunfengClient.java", "reason": "HTTP client timeout config"}]},
                ),
                Evidence(type="gap", source="LLM", summary="LLM summary unavailable"),
                Evidence(type="gap", source="Houyi", summary="Not primary", content={"reason_code": "sql_not_primary_path"}),
            ],
            next_actions=["补充 traceId/requestId、具体时间或上游接口耗时后继续日志/APM 排查"],
        )

        text = formatter.format_markdown_response(response)

        self.assertIn("当前日志已命中 2 条", text)
        self.assertIn("日志：命中 2 条相关记录", text)
        self.assertIn("服务=ares-api", text)
        self.assertIn("关键词=generateRegisterNo、超时、顺丰", text)
        self.assertIn("traceId=trace-1", text)
        self.assertIn("Read timed out", text)
        self.assertIn("service/ShunfengClient.java", text)
        self.assertIn("异常栈、耗时字段、上游返回码", text)
        self.assertNotIn("Found 2 diagnostic log hits", text)
        self.assertNotIn("LLM summary unavailable", text)
        self.assertNotIn("log_success", text)

    def test_markdown_response_explains_houyi_candidate_and_observation(self):
        formatter = WeChatOutputFormatter(max_chunk_chars=2000)
        response = DiagnosisResponse(
            case_id="case-wx",
            summary="需要确认候选患者",
            confidence="low",
            diagnosis_level="insufficient",
            evidence=[
                Evidence(
                    type="sql",
                    source="Houyi",
                    summary="candidate patients",
                    content={"diagnostic_scope": "candidate_resolution", "root_cause_confirmed": False, "data": [{"id": 1}, {"id": 2}]},
                ),
                Evidence(
                    type="sql",
                    source="Houyi",
                    summary="order observed",
                    content={"diagnostic_scope": "business_observation", "root_cause_confirmed": False, "data": [{"id": 123456}]},
                ),
                Evidence(type="gap", source="Houyi", summary="not primary", content={"reason_code": "sql_not_primary_path"}),
            ],
            next_actions=[],
        )

        text = formatter.format_markdown_response(response)

        self.assertIn("业务锚点候选解析", text)
        self.assertIn("找到 2 个候选", text)
        self.assertIn("业务数据观测", text)
        self.assertIn("缺少可确认业务锚点", text)
        self.assertNotIn("Houyi 不是主验证路径", text)

    def test_split_blocks_respects_max_chunk_chars(self):
        formatter = WeChatOutputFormatter(max_chunk_chars=200)
        chunks = formatter.split_blocks(["【一】\n" + "a" * 180, "【二】\n" + "b" * 180])

        self.assertEqual(2, len(chunks))
        self.assertTrue(all(len(item) <= 200 for item in chunks))


if __name__ == "__main__":
    unittest.main()
