from __future__ import annotations

import json
import unittest

from models.support_diagnosis_models import InvestigationCase
from tools.houyi_text_to_sql import ControlledTextToSQLVerifier, HouyiSchemaInspector


class FakeHouyiTool:
    def __init__(self) -> None:
        self.metadata_queries: list[str] = []
        self.safe_queries: list[str] = []

    async def execute_metadata_query(self, sql: str, cluster_name=None):
        self.metadata_queries.append(sql)
        if sql == "SHOW COLUMNS FROM ace_patients_visit":
            return {
                "success": True,
                "columns": ["Field", "Type", "Null", "Key", "Default", "Extra"],
                "data": [
                    ["id", "int(11)", "NO", "PRI", None, "auto_increment"],
                    ["patients_id", "int(11)", "NO", "MUL", None, ""],
                    ["clinical_situation", "varchar(200)", "NO", "", "", ""],
                ],
            }
        if sql == "SHOW COLUMNS FROM ace_patients_visit_order":
            return {
                "success": True,
                "columns": ["Field", "Type", "Null", "Key", "Default", "Extra"],
                "data": [
                    ["id", "int(11)", "NO", "PRI", None, "auto_increment"],
                    ["patients_id", "int(11)", "NO", "MUL", None, ""],
                    ["visit_id", "int(11)", "NO", "MUL", "0", ""],
                    ["order_status", "tinyint(2)", "NO", "", "5", ""],
                ],
            }
        if sql == "SHOW TABLES LIKE 'ace_patients_visit%'":
            return {"success": True, "columns": ["Tables"], "data": [["ace_patients_visit"], ["not_allowed_table"]]}
        return {"success": False, "error": "unknown metadata query"}

    async def execute_safe_query(self, sql: str, cluster_name=None):
        self.safe_queries.append(sql)
        if "bad_field" in sql:
            return {"success": False, "error": "Unknown column 'bad_field'", "data": [], "row_count": 0}
        return {
            "success": True,
            "data": [{"id": 123456, "visit_id": 111904}],
            "row_count": 1,
            "columns": ["id", "visit_id"],
            "cluster": "MES",
        }


class FakeClient:
    configured = True

    def __init__(self, responses: list[dict]) -> None:
        self.responses = list(responses)
        self.messages = []

    async def complete(self, messages):
        self.messages.append(messages)
        return json.dumps(self.responses.pop(0), ensure_ascii=False)


class HouyiTextToSQLTest(unittest.IsolatedAsyncioTestCase):
    async def test_schema_inspector_parses_show_columns(self):
        tool = FakeHouyiTool()
        inspector = HouyiSchemaInspector(tool)

        schema, error = await inspector.inspect_table("ace_patients_visit")

        self.assertEqual("", error)
        self.assertIsNotNone(schema)
        self.assertEqual("varchar(200)", schema.columns["clinical_situation"])
        self.assertEqual(["SHOW COLUMNS FROM ace_patients_visit"], tool.metadata_queries)

    async def test_schema_inspector_rejects_unallowed_table(self):
        inspector = HouyiSchemaInspector(FakeHouyiTool())

        schema, error = await inspector.inspect_table("mysql_user")

        self.assertIsNone(schema)
        self.assertIn("table_not_allowed", error)

    async def test_show_tables_like_filters_to_allowed_tables(self):
        inspector = HouyiSchemaInspector(FakeHouyiTool())

        tables, error = await inspector.show_tables_like("ace_patients_visit%")

        self.assertEqual("", error)
        self.assertEqual(["ace_patients_visit"], tables)

    async def test_trace_only_returns_schema_observation_without_business_query(self):
        tool = FakeHouyiTool()
        verifier = ControlledTextToSQLVerifier(tool, client=FakeClient([]))
        case = InvestigationCase(
            user_input="刚才 traceId=abc123 Data too long for column clinical_situation",
            entities={"trace_id": "abc123", "field": "clinical_situation"},
        )

        evidence = await verifier.execute(case, allow_sql=True)

        reason_codes = [item.content.get("reason_code") for item in evidence]
        self.assertIn("sql_schema_observed", reason_codes)
        self.assertIn("sql_template_not_applicable", reason_codes)
        self.assertEqual([], tool.safe_queries)

    async def test_safe_generated_sql_executes(self):
        tool = FakeHouyiTool()
        client = FakeClient([{
            "query_intent": "按订单查询关联 visit",
            "sql": "SELECT id, visit_id FROM ace_patients_visit_order WHERE id = 123456 LIMIT 1",
            "tables": ["ace_patients_visit_order"],
            "fields": ["id", "visit_id"],
            "business_anchor": "order_id",
            "expected_meaning": "确认订单是否存在及关联 visit",
        }])
        verifier = ControlledTextToSQLVerifier(tool, client=client)
        case = InvestigationCase(user_input="orderId=123456 状态异常", entities={"order_id": "123456"})

        evidence = await verifier.execute(case, allow_sql=True)

        self.assertEqual("sql", evidence[0].type)
        self.assertEqual("sql_text_to_sql_success", evidence[0].content["reason_code"])
        self.assertFalse(evidence[0].content["root_cause_confirmed"])
        self.assertEqual(["SELECT id, visit_id FROM ace_patients_visit_order WHERE id = 123456 LIMIT 1"], tool.safe_queries)

    async def test_invalid_generated_sql_repairs_once(self):
        tool = FakeHouyiTool()
        client = FakeClient([
            {
                "query_intent": "bad",
                "sql": "SELECT * FROM ace_patients_visit_order WHERE id = 123456 LIMIT 1",
                "tables": ["ace_patients_visit_order"],
                "fields": ["id"],
                "business_anchor": "order_id",
                "expected_meaning": "bad",
            },
            {
                "query_intent": "按订单查询关联 visit",
                "sql": "SELECT id, visit_id FROM ace_patients_visit_order WHERE id = 123456 LIMIT 1",
                "tables": ["ace_patients_visit_order"],
                "fields": ["id", "visit_id"],
                "business_anchor": "order_id",
                "expected_meaning": "确认订单是否存在及关联 visit",
            },
        ])
        verifier = ControlledTextToSQLVerifier(tool, client=client)
        case = InvestigationCase(user_input="orderId=123456 状态异常", entities={"order_id": "123456"})

        evidence = await verifier.execute(case, allow_sql=True)

        self.assertEqual("sql_text_to_sql_success", evidence[0].content["reason_code"])
        self.assertEqual("select_star_not_allowed", evidence[0].content["attempts"][0]["error"])
        self.assertEqual(1, len(tool.safe_queries))


if __name__ == "__main__":
    unittest.main()
