from __future__ import annotations

import unittest

from tools.houyi_tool import HouyiTool


class FakeHouyiMCPAdapter:
    def __init__(self):
        self.calls = []

    async def call_tool(self, name, arguments=None):
        self.calls.append((name, arguments or {}))
        if name == "query_sql":
            return {"normalized": [{"id": 1}], "cluster": arguments.get("cluster_name")}
        if name == "list_clusters":
            return [{"name": "MES"}]
        return {}


class HouyiToolMCPAdapterTest(unittest.IsolatedAsyncioTestCase):
    async def test_execute_safe_query_uses_runtime_mcp_adapter(self):
        adapter = FakeHouyiMCPAdapter()
        tool = HouyiTool(default_cluster="MES")
        tool._mcp_adapter = adapter

        result = await tool.execute_safe_query("SELECT id FROM ace_patients")

        self.assertTrue(result["success"])
        self.assertEqual([{"id": 1}], result["data"])
        self.assertEqual("query_sql", adapter.calls[0][0])
        self.assertIn("LIMIT 100", adapter.calls[0][1]["sql_content"])

    async def test_list_clusters_uses_runtime_mcp_adapter(self):
        adapter = FakeHouyiMCPAdapter()
        tool = HouyiTool(default_cluster="MES")
        tool._mcp_adapter = adapter

        result = await tool.list_available_clusters()

        self.assertEqual([{"name": "MES"}], result)
        self.assertEqual("list_clusters", adapter.calls[0][0])


if __name__ == "__main__":
    unittest.main()
