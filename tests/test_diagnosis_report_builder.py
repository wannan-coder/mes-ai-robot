from __future__ import annotations

import unittest

from models.support_diagnosis_models import DiagnosisResponse, Evidence
from services.diagnosis_report_builder import DiagnosisReportBuilder


class DiagnosisReportBuilderTest(unittest.TestCase):
    def test_log_hit_summary_is_rendered_as_human_readable_report(self):
        attempts = [
            {"service": "ares-api", "keywords": ["generateRegisterNo", "timeout"], "time_window": {"raw": "今天上午"}, "hit_count": 4}
        ] + [{"service": "ares-api", "keywords": ["fallback"], "hit_count": 0} for _ in range(13)]
        response = DiagnosisResponse(
            case_id="case-1",
            summary="已验证证据显示：Found 4 diagnostic log hits",
            diagnosis_level="verified",
            evidence=[
                Evidence(
                    type="log",
                    source="LogSearch",
                    summary="Found 4 diagnostic log hits",
                    content={
                        "reason_code": "log_success",
                        "diagnostic_scope": "log_error_match",
                        "root_cause_confirmed": True,
                        "attempts": attempts,
                        "hits": [
                            {"timestamp": "2026-07-07T08:01:00Z", "service": "ares-api", "trace_id": "t1", "message": "generateRegisterNo timeout"},
                            {"timestamp": "2026-07-07T08:02:00Z", "service": "ares-api", "message": "Read timed out"},
                            {"timestamp": "2026-07-07T08:03:00Z", "service": "ares-api", "message": "timeout threshold 10 sec"},
                            {"timestamp": "2026-07-07T08:04:00Z", "service": "ares-api", "message": "fourth"},
                        ],
                    },
                )
            ],
        )

        report = DiagnosisReportBuilder().build(response)
        evidence_text = "\n".join(item.detail for item in report.verified_evidence)

        self.assertIn("日志已命中 4 条", report.conclusion)
        self.assertNotIn("Found 4 diagnostic log hits", report.conclusion)
        self.assertIn("命中查询：服务=ares-api，关键词=generateRegisterNo、timeout，时间窗=今天上午", evidence_text)
        self.assertIn("日志1：时间=2026-07-07T08:01:00Z", evidence_text)
        self.assertIn("traceId=t1", evidence_text)
        self.assertIn("已执行 14 轮日志查询 fallback", evidence_text)
        self.assertNotIn("日志4", evidence_text)

    def test_historical_case_details_are_rendered_and_ids_redacted(self):
        response = DiagnosisResponse(
            case_id="case-1",
            summary="根因倾向：clinical_situation 字段超长",
            diagnosis_level="probable",
            evidence=[
                Evidence(
                    type="historical_case",
                    source="DEN-26993",
                    summary="patientId:1 字段超限",
                    content={
                        "case": {
                            "case_key": "DEN-26993",
                            "title": "医生提交重启订单报错",
                            "root_cause": "patientId:1 的 baseInfo.clinicalSituation 超过 ace_patients_visit.clinical_situation 字段容量",
                            "temporary_solution": "缩短阶段临床情况后重新提交 orderId=123",
                            "related_code": ["VisitOrderController.addVisitBraceOrder", "AcePatientsVisitMapper.updateByPrimaryKeySelective"],
                        }
                    },
                )
            ],
        )

        report = DiagnosisReportBuilder().build(response)
        text = report.historical_references[0].title + "\n" + report.historical_references[0].detail

        self.assertIn("DEN-26993", text)
        self.assertIn("医生提交重启订单报错", text)
        self.assertIn("baseInfo.clinicalSituation", text)
        self.assertIn("缩短阶段临床情况后重新提交", text)
        self.assertIn("VisitOrderController.addVisitBraceOrder", text)
        self.assertIn("[历史业务ID已脱敏]", text)
        self.assertNotIn("patientId:1", text)
        self.assertNotIn("orderId=123", text)

    def test_data_too_long_report_contains_actions_and_long_term_fixes(self):
        response = DiagnosisResponse(
            case_id="case-1",
            summary="根因倾向：Data too long for column clinical_situation",
            diagnosis_level="probable",
            evidence=[Evidence(type="gap", source="Houyi", summary="not primary", content={"reason_code": "sql_not_primary_path"})],
        )

        report = DiagnosisReportBuilder().build(response)
        joined = " ".join(report.immediate_actions + report.verification_steps + report.long_term_fixes + report.evidence_gaps + report.required_inputs)

        self.assertIn("缩短 clinicalSituation", joined)
        self.assertIn("Houyi 字段长度只读模板", joined)
        self.assertIn("字段扩容", joined)
        self.assertIn("输入校验", joined)
        self.assertIn("业务锚点", joined)

    def test_timeout_report_contains_log_apm_and_http_client_guidance(self):
        response = DiagnosisResponse(
            case_id="case-1",
            summary="ares-api generateRegisterNo timeout threshold 10 sec",
            diagnosis_level="verified",
            evidence=[
                Evidence(type="log", source="LogSearch", summary="Found 1 diagnostic log hits", content={"reason_code": "log_success", "hits": [{"message": "timeout"}]}),
                Evidence(type="graph", source="Graphify", summary="located", content={"modules": [{"path": "SfExpressRpcApi.java"}]}),
            ],
        )

        report = DiagnosisReportBuilder().build(response)
        joined = " ".join(report.immediate_actions + report.verification_steps + report.long_term_fixes + [item.detail for item in report.code_candidates])

        self.assertIn("异常栈", joined)
        self.assertIn("traceId/requestId", joined)
        self.assertIn("HTTP client", joined)
        self.assertIn("上游接口耗时监控", joined)
        self.assertIn("SfExpressRpcApi.java", joined)

    def test_gap_reason_codes_become_gaps_and_required_inputs(self):
        response = DiagnosisResponse(
            case_id="case-1",
            summary="证据不足",
            diagnosis_level="insufficient",
            evidence=[
                Evidence(type="gap", source="LogSearch", summary="no hits", content={"reason_code": "log_no_hits"}),
                Evidence(type="gap", source="Houyi", summary="not applicable", content={"reason_code": "sql_template_not_applicable"}),
            ],
        )

        report = DiagnosisReportBuilder().build(response)
        joined = " ".join(report.evidence_gaps + report.required_inputs)

        self.assertIn("日志查询条件未命中", joined)
        self.assertIn("traceId/requestId", joined)
        self.assertIn("Houyi 暂未形成数据库验证证据", joined)
        self.assertIn("patientId、orderId、visitId", joined)


if __name__ == "__main__":
    unittest.main()
