from __future__ import annotations

import unittest

from tools.houyi_query_templates import HouyiSQLVerifier


class FakeHouyiTool:
    def __init__(self):
        self.sql = ""

    async def execute_safe_query(self, sql, cluster_name=None):
        self.sql = sql
        return {"success": True, "data": [{"id": 1}], "row_count": 1, "cluster": "MES"}


class EmptyHouyiTool:
    async def execute_safe_query(self, sql, cluster_name=None):
        return {"success": True, "data": [], "row_count": 0, "cluster": "MES"}


class AuthFailedHouyiTool:
    async def execute_safe_query(self, sql, cluster_name=None):
        return {
            "success": False,
            "data": [],
            "row_count": 0,
            "error": "not authenticated: run `houyi login` or set HOUYI_COOKIE",
            "cluster": "MES",
        }


class CandidateHouyiTool:
    def __init__(self, rows):
        self.rows = rows
        self.sql = ""

    async def execute_safe_query(self, sql, cluster_name=None):
        self.sql = sql
        return {"success": True, "data": self.rows, "row_count": len(self.rows), "cluster": "MES"}


class HouyiQueryTemplatesTest(unittest.IsolatedAsyncioTestCase):
    async def test_disabled_by_default(self):
        evidence = await HouyiSQLVerifier(FakeHouyiTool()).execute_template(
            "visit_by_patient_id", {"patient_id": 54748}
        )
        self.assertEqual("gap", evidence.type)
        self.assertIn("disabled", evidence.summary)
        self.assertEqual("sql_disabled", evidence.content["reason_code"])

    async def test_unknown_template_rejected(self):
        evidence = await HouyiSQLVerifier(FakeHouyiTool()).execute_template("drop_table", {}, allow_sql=True)
        self.assertEqual("gap", evidence.type)
        self.assertIn("Unknown", evidence.summary)
        self.assertEqual("sql_template_missing", evidence.content["reason_code"])

    async def test_template_executes_when_allowed(self):
        evidence = await HouyiSQLVerifier(FakeHouyiTool()).execute_template(
            "visit_by_patient_id", {"patient_id": 54748}, allow_sql=True
        )
        self.assertEqual("sql", evidence.type)
        self.assertEqual(1, evidence.content["row_count"])
        self.assertEqual("visit_by_patient_id", evidence.content["template"])
        self.assertEqual("sql_success", evidence.content["reason_code"])

    async def test_field_length_template_rejects_unlisted_field(self):
        evidence = await HouyiSQLVerifier(FakeHouyiTool()).execute_template(
            "field_length_check",
            {"table": "ace_patients_visit", "field": "password", "id_field": "id", "id_value": 1},
            allow_sql=True,
        )
        self.assertEqual("gap", evidence.type)
        self.assertIn("not allowed", evidence.content["error"])
        self.assertEqual("sql_template_missing", evidence.content["reason_code"])

    async def test_empty_result_is_explicit_no_rows_gap(self):
        evidence = await HouyiSQLVerifier(EmptyHouyiTool()).execute_template(
            "visit_by_patient_id", {"patient_id": 54748}, allow_sql=True
        )

        self.assertEqual("gap", evidence.type)
        self.assertEqual("sql_no_rows", evidence.content["reason_code"])

    async def test_auth_failure_maps_to_reason_code(self):
        evidence = await HouyiSQLVerifier(AuthFailedHouyiTool()).execute_template(
            "visit_by_patient_id", {"patient_id": 54748}, allow_sql=True
        )

        self.assertEqual("gap", evidence.type)
        self.assertEqual("sql_auth_failed", evidence.content["reason_code"])

    async def test_visit_field_length_by_patient_id_template(self):
        tool = FakeHouyiTool()
        evidence = await HouyiSQLVerifier(tool).execute_template(
            "visit_field_length_by_patient_id",
            {"patient_id": 73657, "field": "clinical_situation"},
            allow_sql=True,
        )

        self.assertEqual("sql", evidence.type)
        self.assertEqual("visit_field_length_by_patient_id", evidence.content["template"])
        self.assertIn("CHAR_LENGTH(clinical_situation)", tool.sql)
        self.assertIn("patients_id = 73657", tool.sql)

    async def test_visit_field_length_by_visit_id_template(self):
        tool = FakeHouyiTool()
        evidence = await HouyiSQLVerifier(tool).execute_template(
            "visit_field_length_by_visit_id",
            {"visit_id": 217819, "field": "clinical_situation"},
            allow_sql=True,
        )

        self.assertEqual("sql", evidence.type)
        self.assertIn("id = 217819", tool.sql)

    async def test_order_status_template_uses_real_order_columns(self):
        tool = FakeHouyiTool()
        evidence = await HouyiSQLVerifier(tool).execute_template(
            "order_status_by_order_id",
            {"order_id": 123456},
            allow_sql=True,
        )

        self.assertEqual("sql", evidence.type)
        self.assertIn("patients_id", tool.sql)
        self.assertIn("visit_id", tool.sql)
        self.assertIn("order_status", tool.sql)
        self.assertNotIn("patient_id", tool.sql)
        self.assertNotIn("create_time", tool.sql)

    async def test_visit_field_length_by_order_id_template(self):
        tool = FakeHouyiTool()
        evidence = await HouyiSQLVerifier(tool).execute_template(
            "visit_field_length_by_order_id",
            {"order_id": 123456, "field": "clinical_situation"},
            allow_sql=True,
        )

        self.assertEqual("sql", evidence.type)
        self.assertIn("ace_patients_visit_order o", tool.sql)
        self.assertIn("LEFT JOIN ace_patients_visit v ON v.id = o.visit_id", tool.sql)
        self.assertIn("CHAR_LENGTH(v.clinical_situation)", tool.sql)
        self.assertIn("o.id = 123456", tool.sql)
        self.assertEqual("field_length_observation", evidence.content["diagnostic_scope"])
        self.assertFalse(evidence.content["root_cause_confirmed"])

    async def test_patients_by_name_is_candidate_resolution(self):
        tool = CandidateHouyiTool([{"id": 1, "name": "王小波"}, {"id": 2, "name": "王小波"}])
        verifier = HouyiSQLVerifier(tool)
        case = type("Case", (), {"entities": {"patient_name": "王小波"}, "clues": None})()

        evidence = (await verifier.resolve_anchor(case, allow_sql=True))[0]

        self.assertEqual("sql", evidence.type)
        self.assertEqual("candidate_resolution", evidence.content["diagnostic_scope"])
        self.assertFalse(evidence.content["root_cause_confirmed"])
        self.assertIn("WHERE name = '王小波'", tool.sql)
        self.assertIn("LIMIT 10", tool.sql)

    async def test_order_status_is_business_observation_not_root_cause(self):
        evidence = await HouyiSQLVerifier(FakeHouyiTool()).execute_template(
            "order_status_by_order_id",
            {"order_id": 123456},
            allow_sql=True,
        )

        self.assertEqual("business_observation", evidence.content["diagnostic_scope"])
        self.assertFalse(evidence.content["root_cause_confirmed"])

    async def test_patient_name_template_rejects_unsafe_value(self):
        evidence = await HouyiSQLVerifier(FakeHouyiTool()).execute_template(
            "patients_by_name",
            {"patient_name": "王小波'; DROP TABLE ace_patients; --"},
            allow_sql=True,
        )

        self.assertEqual("gap", evidence.type)
        self.assertEqual("sql_template_missing", evidence.content["reason_code"])


if __name__ == "__main__":
    unittest.main()
