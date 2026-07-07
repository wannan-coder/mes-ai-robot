from __future__ import annotations

import os
import re
from typing import Any

from tools.houyi_cli_adapter import HouyiCliClient, create_houyi_cli_client_from_env
from tools.mcp_stdio_adapter import MCPStdioToolAdapter, create_houyi_mcp_adapter_from_env
from tools.mcp_tool_registry import MCPToolRegistry


class HouyiTool:
    """Houyi read-only validation tool."""

    SELECT_ONLY_PATTERN = re.compile(r"^\s*SELECT\s+", re.IGNORECASE)
    METADATA_QUERY_PATTERN = re.compile(
        r"^\s*SHOW\s+(?:TABLES\s+LIKE\s+'[A-Za-z0-9_%]+'|COLUMNS\s+FROM\s+`?[A-Za-z0-9_]+`?)\s*;?\s*$",
        re.IGNORECASE,
    )
    DANGEROUS_KEYWORDS = re.compile(
        r"\b(INSERT|UPDATE|DELETE|DROP|CREATE|ALTER|TRUNCATE|GRANT|REVOKE)\b",
        re.IGNORECASE,
    )
    DEFAULT_LIMIT = 100
    MAX_LIMIT = 1000

    def __init__(
        self,
        default_cluster: str = "MES",
        query_timeout: int = 30,
        tool_registry: MCPToolRegistry | None = None,
        cli_client: HouyiCliClient | None = None,
    ):
        self.default_cluster = os.getenv("HOUYI_DEFAULT_CLUSTER", default_cluster)
        self.query_timeout = query_timeout
        self.tool_registry = tool_registry
        self.cli_client = cli_client if cli_client is not None else create_houyi_cli_client_from_env()
        self._mcp_tools: dict[str, Any] | None = None
        self._mcp_adapter: MCPStdioToolAdapter | None = create_houyi_mcp_adapter_from_env()

    def set_mcp_tools(self, mcp_tools: dict[str, Any]) -> None:
        self._mcp_tools = mcp_tools

    async def close(self) -> None:
        if self.tool_registry is not None:
            await self.tool_registry.close()
        if self._mcp_adapter is not None:
            await self._mcp_adapter.close()

    def _validate_sql(self, sql: str) -> tuple[bool, str]:
        if not self.SELECT_ONLY_PATTERN.match(sql):
            return False, "Only SELECT statements are allowed"
        if self.DANGEROUS_KEYWORDS.search(sql):
            return False, "SQL contains dangerous keywords"
        return True, ""

    def _add_limit(self, sql: str) -> str:
        sql = sql.strip().rstrip(";")
        limit_match = re.search(r"\bLIMIT\s+(\d+)\s*$", sql, re.IGNORECASE)
        if limit_match:
            current_limit = int(limit_match.group(1))
            if current_limit > self.MAX_LIMIT:
                return re.sub(r"\bLIMIT\s+\d+\s*$", f"LIMIT {self.MAX_LIMIT}", sql, flags=re.IGNORECASE)
            return sql
        return f"{sql} LIMIT {self.DEFAULT_LIMIT}"

    async def execute_safe_query(self, sql: str, cluster_name: str | None = None) -> dict:
        is_valid, error = self._validate_sql(sql)
        if not is_valid:
            return self._failure(error, cluster_name)

        safe_sql = self._add_limit(sql)
        try:
            if self.cli_client is not None and self.cli_client.configured:
                return await self.cli_client.query(safe_sql, limit=self.DEFAULT_LIMIT)
            return await self._call_mcp_query_sql(safe_sql, cluster_name)
        except Exception as exc:
            return self._failure(str(exc), cluster_name)

    async def execute_metadata_query(self, sql: str, cluster_name: str | None = None) -> dict:
        """Execute tightly-scoped schema inspection SQL."""
        safe_sql = sql.strip().rstrip(";")
        if not self.METADATA_QUERY_PATTERN.match(safe_sql):
            return self._failure("Only SHOW TABLES LIKE and SHOW COLUMNS FROM metadata queries are allowed", cluster_name)
        try:
            if self.cli_client is not None and self.cli_client.configured:
                return await self.cli_client.query(safe_sql, limit=self.MAX_LIMIT)
            return await self._call_mcp_query_sql(safe_sql, cluster_name)
        except Exception as exc:
            return self._failure(str(exc), cluster_name)

    async def _call_mcp_query_sql(self, sql: str, cluster_name: str | None = None) -> dict:
        args = {
            "cluster_name": cluster_name or self.default_cluster,
            "sql_content": sql,
        }
        if self.tool_registry is not None:
            raw_result = await self.tool_registry.call("houyimcp.query_sql", args)
            return self._parse_mcp_result(raw_result)

        if self._mcp_tools and "query_sql" in self._mcp_tools:
            raw_result = await self._mcp_tools["query_sql"](**args)
            return self._parse_mcp_result(raw_result)

        if self._mcp_adapter is not None:
            raw_result = await self._mcp_adapter.call_tool("query_sql", args)
            return self._parse_mcp_result(raw_result)

        return await self._direct_http_query(sql, cluster_name)

    async def _direct_http_query(self, sql: str, cluster_name: str | None = None) -> dict:
        cookie = os.getenv("HOUYI_COOKIE", "")
        if not cookie:
            return self._failure("HOUYI_COOKIE not configured and Houyi CLI is unavailable", cluster_name)
        return self._failure("Direct HTTP query not implemented, use Houyi CLI or MCP tools", cluster_name)

    def _parse_mcp_result(self, raw_result: Any) -> dict:
        if isinstance(raw_result, dict):
            if "normalized" in raw_result:
                normalized = raw_result["normalized"]
                return {
                    "success": True,
                    "data": normalized if isinstance(normalized, list) else [normalized],
                    "error": None,
                    "row_count": len(normalized) if isinstance(normalized, list) else 1,
                    "cluster": raw_result.get("cluster", self.default_cluster),
                }
            if "data" in raw_result:
                data = raw_result["data"] or []
                return {
                    "success": bool(raw_result.get("success", True)),
                    "data": data,
                    "error": raw_result.get("error"),
                    "row_count": len(data) if isinstance(data, list) else 1,
                    "cluster": raw_result.get("cluster", self.default_cluster),
                }
        return {
            "success": True,
            "data": [raw_result] if raw_result else [],
            "error": None,
            "row_count": 1 if raw_result else 0,
            "cluster": self.default_cluster,
        }

    async def query_by_business_id(
        self,
        table: str,
        id_field: str,
        id_value: str | int,
        columns: list[str] | None = None,
        cluster_name: str | None = None,
    ) -> dict:
        cols = ", ".join(columns) if columns else "*"
        sql = f"SELECT {cols} FROM {table} WHERE {id_field} = {id_value}"
        return await self.execute_safe_query(sql, cluster_name)

    async def verify_field_value(
        self,
        table: str,
        id_field: str,
        id_value: str | int,
        field: str,
        expected_value: Any,
        cluster_name: str | None = None,
    ) -> dict:
        result = await self.query_by_business_id(
            table=table,
            id_field=id_field,
            id_value=id_value,
            columns=[field],
            cluster_name=cluster_name,
        )
        if not result["success"]:
            return {"success": False, "actual_value": None, "expected_value": expected_value, "match": False, "error": result["error"]}
        if not result["data"]:
            return {"success": False, "actual_value": None, "expected_value": expected_value, "match": False, "error": "No data found"}
        actual_value = result["data"][0].get(field)
        return {"success": True, "actual_value": actual_value, "expected_value": expected_value, "match": actual_value == expected_value, "error": None}

    async def query_order_info(self, order_id: int, cluster_name: str | None = None) -> dict:
        return await self.query_by_business_id(
            table="ace_patients_visit_order",
            id_field="id",
            id_value=order_id,
            columns=["id", "diaphragm_code", "order_status", "patients_id", "visit_id", "created_at", "updated_at"],
            cluster_name=cluster_name,
        )

    async def list_available_clusters(self) -> list[dict]:
        try:
            if self.tool_registry is not None:
                result = await self.tool_registry.call("houyimcp.list_clusters", {})
                return result if isinstance(result, list) else [result]
            if self._mcp_tools and "list_clusters" in self._mcp_tools:
                return await self._mcp_tools["list_clusters"]()
            if self._mcp_adapter is not None:
                result = await self._mcp_adapter.call_tool("list_clusters", {})
                return result if isinstance(result, list) else [result]
            return []
        except Exception as exc:
            return [{"error": str(exc)}]

    def _failure(self, error: str, cluster_name: str | None = None) -> dict:
        return {
            "success": False,
            "data": [],
            "error": error,
            "row_count": 0,
            "cluster": cluster_name or self.default_cluster,
        }


def create_houyi_tool(
    default_cluster: str = "MES",
    query_timeout: int = 30,
    tool_registry: MCPToolRegistry | None = None,
) -> HouyiTool:
    return HouyiTool(default_cluster, query_timeout, tool_registry=tool_registry)
