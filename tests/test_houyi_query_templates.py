from __future__ import annotations

import unittest

from tools.houyi_query_templates import HouyiSQLVerifier


class FakeHouyiTool:
    async def execute_safe_query(self, sql, cluster_name=None):
        return {"success": True, "data": [{"id": 1}], "row_count": 1, "cluster": "MES"}


class HouyiQueryTemplatesTest(unittest.IsolatedAsyncioTestCase):
    async def test_disabled_by_default(self):
        evidence = await HouyiSQLVerifier(FakeHouyiTool()).execute_template(
            "visit_by_patient_id", {"patient_id": 54748}
        )
        self.assertEqual("gap", evidence.type)
        self.assertIn("disabled", evidence.summary)

    async def test_unknown_template_rejected(self):
        evidence = await HouyiSQLVerifier(FakeHouyiTool()).execute_template("drop_table", {}, allow_sql=True)
        self.assertEqual("gap", evidence.type)
        self.assertIn("Unknown", evidence.summary)

    async def test_template_executes_when_allowed(self):
        evidence = await HouyiSQLVerifier(FakeHouyiTool()).execute_template(
            "visit_by_patient_id", {"patient_id": 54748}, allow_sql=True
        )
        self.assertEqual("sql", evidence.type)
        self.assertEqual(1, evidence.content["row_count"])
        self.assertEqual("visit_by_patient_id", evidence.content["template"])

    async def test_field_length_template_rejects_unlisted_field(self):
        evidence = await HouyiSQLVerifier(FakeHouyiTool()).execute_template(
            "field_length_check",
            {"table": "ace_patients_visit", "field": "password", "id_field": "id", "id_value": 1},
            allow_sql=True,
        )
        self.assertEqual("gap", evidence.type)
        self.assertIn("not allowed", evidence.content["error"])


if __name__ == "__main__":
    unittest.main()
