from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from services.diagnosis_store import DiagnosisStore
from tools.houyi_query_templates import HouyiSQLVerifier
from tools.mcp_config import MCPConfigLoader
from tools.mcp_tool_registry import MCPToolRegistry
from tools.sanitizer import sanitize_text


class FakeAdapter:
    def __init__(self, config):
        pass

    async def call_tool(self, name, arguments=None):
        raise RuntimeError("token=abcdefghijklmnopqrstuvwxyz1234567890")

    async def close(self):
        pass


class FakeHouyiTool:
    async def execute_safe_query(self, sql, cluster_name=None):
        return {"success": True, "data": [], "row_count": 0, "cluster": "MES"}


class SupportDiagnosisSecurityTest(unittest.IsolatedAsyncioTestCase):
    async def test_non_whitelisted_houyi_field_returns_gap(self):
        evidence = await HouyiSQLVerifier(FakeHouyiTool()).execute_template(
            "field_length_check",
            {"table": "ace_patients_visit", "field": "password", "id_field": "id", "id_value": 1},
            allow_sql=True,
        )
        self.assertEqual("gap", evidence.type)
        self.assertIn("not allowed", evidence.content["error"])

    async def test_mcp_audit_sanitizes_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_path = root / ".mcp.json"
            config_path.write_text(json.dumps({
                "mcpServers": {"houyimcp": {"command": "houyi.exe", "tools": ["query_sql"]}}
            }), encoding="utf-8")
            db_path = root / "diagnosis.db"
            store = DiagnosisStore(db_path)
            registry = MCPToolRegistry(
                MCPConfigLoader(config_path),
                adapter_factory=lambda config: FakeAdapter(config),
                timeout_seconds=1,
                audit_store=store,
            )

            with self.assertRaises(RuntimeError):
                await registry.call("houyimcp.query_sql", {"sql_content": "SELECT 1"}, case_id="case-1")

            conn = sqlite3.connect(db_path)
            try:
                row = conn.execute("SELECT * FROM diagnosis_tool_calls").fetchone()
            finally:
                conn.close()
            self.assertIsNotNone(row)
            self.assertNotIn("abcdefghijklmnopqrstuvwxyz1234567890", row[6])
            self.assertIn("token=***", row[6])

    async def test_sanitizer_masks_sensitive_log_content(self):
        text = sanitize_text("phone=13800138000 cookie=sessionidabcdefghijklmnopqrstuvwxyz123456")
        self.assertNotIn("13800138000", text)
        self.assertNotIn("sessionidabcdefghijklmnopqrstuvwxyz123456", text)


if __name__ == "__main__":
    unittest.main()

