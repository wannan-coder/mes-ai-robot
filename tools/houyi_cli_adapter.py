from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from tools.cli_runner import SubprocessCliRunner


class HouyiCliClient:
    def __init__(
        self,
        cli_path: str,
        instance_name: str,
        db_name: str,
        runner: Any | None = None,
        timeout_seconds: float = 30,
    ) -> None:
        self.cli_path = cli_path
        self.instance_name = instance_name
        self.db_name = db_name
        self.runner = runner or SubprocessCliRunner()
        self.timeout_seconds = timeout_seconds

    @property
    def configured(self) -> bool:
        return bool(self.cli_path and self.instance_name and self.db_name)

    async def whoami(self) -> dict[str, Any]:
        if not self.configured:
            return {"success": False, "error": "Houyi CLI is not configured"}
        code, stdout, stderr = await self.runner.run([self.cli_path, "whoami", "--json"], timeout_seconds=self.timeout_seconds)
        if code != 0:
            return {"success": False, "error": stderr.strip() or stdout.strip()}
        data = self._parse_json(stdout)
        return data if isinstance(data, dict) else {"success": True, "data": data}

    async def query(self, sql: str, limit: int = 100) -> dict[str, Any]:
        if not self.configured:
            return self._failure("Houyi CLI is not configured")
        temp_path = ""
        try:
            with tempfile.NamedTemporaryFile("w", suffix=".sql", delete=False, encoding="utf-8") as handle:
                handle.write(sql.strip().rstrip(";") + "\n")
                temp_path = handle.name
            args = [
                self.cli_path,
                "query",
                "-i",
                self.instance_name,
                "-d",
                self.db_name,
                "-f",
                temp_path,
                "--limit",
                str(limit),
                "--json",
            ]
            code, stdout, stderr = await self.runner.run(args, timeout_seconds=self.timeout_seconds)
            if code != 0:
                return self._failure(stderr.strip() or stdout.strip())
            parsed = self._parse_json(stdout)
            return self._normalize(parsed)
        finally:
            if temp_path:
                Path(temp_path).unlink(missing_ok=True)

    def _parse_json(self, text: str) -> Any:
        text = text.strip()
        if not text:
            return {}
        return json.loads(text)

    def _normalize(self, parsed: Any) -> dict[str, Any]:
        if isinstance(parsed, dict):
            data = parsed.get("data", parsed.get("rows", parsed.get("result", [])))
            if isinstance(data, dict):
                data = [data]
            if data is None:
                data = []
            return {
                "success": bool(parsed.get("success", parsed.get("ok", True))),
                "data": data if isinstance(data, list) else [data],
                "row_count": int(parsed.get("row_count", len(data) if isinstance(data, list) else 1)),
                "error": parsed.get("error"),
                "cluster": self.instance_name,
                "columns": parsed.get("columns", []),
            }
        if isinstance(parsed, list):
            return {"success": True, "data": parsed, "row_count": len(parsed), "error": None, "cluster": self.instance_name}
        return {"success": True, "data": [parsed] if parsed else [], "row_count": 1 if parsed else 0, "error": None, "cluster": self.instance_name}

    def _failure(self, error: str) -> dict[str, Any]:
        return {"success": False, "data": [], "row_count": 0, "error": error, "cluster": self.instance_name}


def create_houyi_cli_client_from_env() -> HouyiCliClient | None:
    if os.getenv("HOUYI_AUTO_ENABLED", "true").lower() not in {"1", "true", "yes", "on"}:
        return None
    cli_path = os.getenv("HOUYI_CLI_PATH", "")
    instance_name = os.getenv("HOUYI_INSTANCE_NAME", "")
    db_name = os.getenv("HOUYI_DB_NAME", "")
    if not (cli_path and instance_name and db_name):
        return None
    return HouyiCliClient(cli_path=cli_path, instance_name=instance_name, db_name=db_name)
