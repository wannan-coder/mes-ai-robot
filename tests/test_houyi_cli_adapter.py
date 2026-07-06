from __future__ import annotations

import unittest

from tools.houyi_cli_adapter import HouyiCliClient


class FakeCliRunner:
    def __init__(self):
        self.calls = []

    async def run(self, args, input_text=None, timeout_seconds=30):
        self.calls.append((args, input_text, timeout_seconds))
        return 0, '{"success": true, "data": [{"id": 1}], "row_count": 1}', ""


class HouyiCliAdapterTest(unittest.IsolatedAsyncioTestCase):
    async def test_query_uses_instance_database_file_and_json_output(self):
        runner = FakeCliRunner()
        client = HouyiCliClient(
            cli_path="houyi",
            instance_name="悦见-生产-MES及数据中心",
            db_name="prod_acedental_v3",
            runner=runner,
        )

        result = await client.query("SELECT id FROM ace_patients LIMIT 1")

        self.assertTrue(result["success"])
        self.assertEqual([{"id": 1}], result["data"])
        args = runner.calls[0][0]
        self.assertIn("query", args)
        self.assertIn("悦见-生产-MES及数据中心", args)
        self.assertIn("prod_acedental_v3", args)
        self.assertIn("--json", args)
        self.assertIn("-f", args)


if __name__ == "__main__":
    unittest.main()
