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

    def test_patient_id_does_not_become_trace_id(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(
            message="今天上午 patientId:4 提交订单报错，提示 Data too long for column clinical_situation"
        ))

        self.assertEqual("4", case.entities["patient_id"])
        self.assertNotIn("trace_id", case.entities)
        self.assertEqual("4", case.clues.patient_id.value)
        self.assertIsNone(case.clues.trace_id)

    def test_patient_id_without_separator(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(
            message="今天上午 patientId444: 提交订单报错，提示 Data too long for column clinical_situation"
        ))

        self.assertEqual("444", case.entities["patient_id"])
        self.assertNotIn("trace_id", case.entities)

    def test_trace_id_still_extracts(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(
            message="今天上午 traceId:abc123 提交订单报错"
        ))

        self.assertEqual("abc123", case.entities["trace_id"])
        self.assertEqual("abc123", case.clues.trace_id.value)

    def test_time_window_is_not_greedy(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(
            message="今天上午 patientId:4 提交订单报错，提示 Data too long for column clinical_situation"
        ))

        self.assertEqual("今天上午", case.time_window)
        self.assertEqual("今天上午", case.clues.time_window.raw)

    def test_extracts_service_api_and_timeout(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(
            message="今天上午 ares-api 请求门诊流水号接口 generateRegisterNo 超时，提示 timeout threshold 10 sec"
        ))

        self.assertEqual("ares-api", case.entities["service"])
        self.assertEqual("generateRegisterNo", case.entities["api_name"])
        self.assertEqual("ares-api", case.clues.service_candidates[0].value)
        self.assertEqual("generateRegisterNo", case.clues.api_names[0].value)
        self.assertIn("timeout", case.entities.get("error_type", ""))

    def test_extracts_external_api_timeout_family(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(
            message="最近半小时 ares-api generateRegisterNo 调顺丰接口超时"
        ))

        self.assertEqual("最近半小时", case.time_window)
        self.assertEqual("最近半小时", case.clues.time_window.raw)
        self.assertEqual("ares-api", case.entities["service"])
        self.assertEqual("generateRegisterNo", case.entities["api_name"])
        self.assertEqual("顺丰", case.entities["external_service"])
        self.assertEqual("external_api_timeout", case.entities["problem_family"])
        self.assertEqual("顺丰", case.clues.external_services[0].value)
        self.assertEqual("external_api_timeout", case.clues.problem_families[0].value)
        self.assertNotIn("business_anchor", case.missing_slots)

    def test_normalizes_external_clinical_situation_field(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(
            message="最近 patientId:73657 baseInfo.clinicalSituation 保存失败"
        ))

        self.assertEqual("clinical_situation", case.entities["field"])
        self.assertEqual("clinical_situation", case.clues.fields[0].value)

    def test_log_path_field_is_not_treated_as_sql_field(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(
            message="查 ares-api fields.app=ares-api 的 timeout 日志"
        ))

        self.assertNotEqual("fields.app", case.entities.get("field"))
        self.assertTrue(all(item.value != "fields.app" for item in case.clues.fields))

    def test_extracts_patient_name_as_weak_business_anchor(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(
            message="患者王小波今天上午提交订单失败"
        ))

        self.assertEqual("王小波", case.entities["patient_name"])
        self.assertEqual("王小波", case.clues.patient_name.value)
        self.assertEqual("medium", case.clues.patient_name.confidence)
        self.assertEqual("今天上午", case.time_window)
        self.assertIn("失败", case.entities["error_type"])
        self.assertNotIn("business_anchor", case.missing_slots)
        self.assertNotIn("patient_id", case.entities)

    def test_extracts_phone_suffix_register_no_and_staff_clues(self):
        case = CaseBuilder().build(SupportDiagnosisRequest(
            message="今天下午 手机号后四位1234 的患者 门诊流水号 ABC123 机构杭州门店 医生陈杰 保存失败"
        ))

        self.assertEqual("1234", case.entities["phone_suffix"])
        self.assertEqual("ABC123", case.entities["register_no"])
        self.assertEqual("杭州门店", case.entities["organization_name"])
        self.assertEqual("陈杰", case.entities["doctor_name"])
        self.assertEqual("1234", case.clues.phone_suffix.value)
        self.assertEqual("ABC123", case.clues.register_no.value)


if __name__ == "__main__":
    unittest.main()
