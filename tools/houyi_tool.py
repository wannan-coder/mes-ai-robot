"""
Houyi 数据库只读验证工具 - 用于问题分析中的数据验证

通过 Houyi MCP 执行只读 SQL 查询，验证业务数据状态。
所有查询自动添加 LIMIT，确保只读安全。
"""

from __future__ import annotations

import os
import re
from typing import Any


class HouyiTool:
    """Houyi 数据库只读验证工具

    提供安全的只读 SQL 查询能力，用于：
    - 验证订单数据状态
    - 查询业务字段实际值
    - 关联业务 ID 查询多表数据

    安全措施：
    - 自动添加 LIMIT 限制
    - 禁止 INSERT/UPDATE/DELETE/DROP 等写操作
    - 查询超时保护
    """

    # 只允许 SELECT 语句
    SELECT_ONLY_PATTERN = re.compile(r"^\s*SELECT\s+", re.IGNORECASE)
    # 危险关键字
    DANGEROUS_KEYWORDS = re.compile(
        r"\b(INSERT|UPDATE|DELETE|DROP|CREATE|ALTER|TRUNCATE|GRANT|REVOKE)\b",
        re.IGNORECASE
    )
    # 默认 LIMIT
    DEFAULT_LIMIT = 100
    # 最大 LIMIT
    MAX_LIMIT = 1000

    def __init__(
        self,
        default_cluster: str = "MES",
        query_timeout: int = 30,
    ):
        """
        初始化 Houyi 工具。

        Args:
            default_cluster: 默认数据库集群名称
            query_timeout: 查询超时时间（秒）
        """
        self.default_cluster = os.getenv("HOUYI_DEFAULT_CLUSTER", default_cluster)
        self.query_timeout = query_timeout
        self._mcp_tools: dict[str, Any] | None = None

    def set_mcp_tools(self, mcp_tools: dict[str, Any]) -> None:
        """设置 MCP 工具引用（由 Agent 注入）"""
        self._mcp_tools = mcp_tools

    async def _call_query_sql(
        self,
        sql: str,
        cluster_name: str | None = None,
    ) -> dict:
        """
        调用 Houyi MCP 执行 SQL 查询。

        Args:
            sql: SQL 查询语句
            cluster_name: 集群名称

        Returns:
            查询结果
        """
        # 使用全局 MCP 工具
        # 注意：这里使用动态导入避免循环依赖
        from mcp import McpToolsRegistry
        return await McpToolsRegistry.call(
            "mcp__houyimcp__query_sql",
            {
                "cluster_name": cluster_name or self.default_cluster,
                "sql_content": sql,
            },
        )

    def _validate_sql(self, sql: str) -> tuple[bool, str]:
        """
        验证 SQL 安全性。

        Returns:
            (是否安全, 错误信息)
        """
        if not self.SELECT_ONLY_PATTERN.match(sql):
            return False, "Only SELECT statements are allowed"

        if self.DANGEROUS_KEYWORDS.search(sql):
            return False, "SQL contains dangerous keywords"

        return True, ""

    def _add_limit(self, sql: str) -> str:
        """
        自动添加 LIMIT 子句。

        如果 SQL 中已有 LIMIT，确保不超过 MAX_LIMIT。
        """
        sql = sql.strip().rstrip(";")

        # 检查是否已有 LIMIT
        limit_match = re.search(r"\bLIMIT\s+(\d+)\s*$", sql, re.IGNORECASE)
        if limit_match:
            current_limit = int(limit_match.group(1))
            if current_limit > self.MAX_LIMIT:
                sql = re.sub(
                    r"\bLIMIT\s+\d+\s*$",
                    f"LIMIT {self.MAX_LIMIT}",
                    sql,
                    flags=re.IGNORECASE
                )
            return sql

        # 添加默认 LIMIT
        return f"{sql} LIMIT {self.DEFAULT_LIMIT}"

    async def execute_safe_query(
        self,
        sql: str,
        cluster_name: str | None = None,
    ) -> dict:
        """
        执行安全的只读 SQL 查询。

        Args:
            sql: SELECT 语句
            cluster_name: 数据库集群名称（默认使用 default_cluster）

        Returns:
            {
                "success": bool,
                "data": list[dict],  # 查询结果
                "error": str | None,
                "row_count": int,
                "cluster": str,
            }

        Example:
            >>> tool.execute_safe_query(
            ...     "SELECT id, diaphragm_code FROM ace_patients_visit_order WHERE id = 199830"
            ... )
            {'success': True, 'data': [{'id': 199830, 'diaphragm_code': '5KS'}], 'row_count': 1}
        """
        # 验证 SQL
        is_valid, error = self._validate_sql(sql)
        if not is_valid:
            return {
                "success": False,
                "data": [],
                "error": error,
                "row_count": 0,
                "cluster": cluster_name or self.default_cluster,
            }

        # 添加 LIMIT
        safe_sql = self._add_limit(sql)

        try:
            # 直接使用 MCP 工具调用
            result = await self._call_mcp_query_sql(safe_sql, cluster_name)
            return result
        except Exception as e:
            return {
                "success": False,
                "data": [],
                "error": str(e),
                "row_count": 0,
                "cluster": cluster_name or self.default_cluster,
            }

    async def _call_mcp_query_sql(
        self,
        sql: str,
        cluster_name: str | None = None,
    ) -> dict:
        """调用 MCP 工具执行 SQL"""
        # 这里需要通过 Agent 注入的 MCP 工具调用
        # 由于 Houyi MCP 是全局可用的，我们使用动态方式调用
        import asyncio

        # 尝试直接调用全局 MCP 工具
        try:
            # 方式1: 使用注入的 MCP 工具
            if self._mcp_tools and "query_sql" in self._mcp_tools:
                raw_result = await self._mcp_tools["query_sql"](
                    cluster_name=cluster_name or self.default_cluster,
                    sql_content=sql,
                )
                return self._parse_mcp_result(raw_result)

            # 方式2: 使用环境变量中的 Cookie 直接调用
            # 这里作为 fallback
            return await self._direct_http_query(sql, cluster_name)
        except Exception as e:
            raise RuntimeError(f"Houyi query failed: {e}") from e

    async def _direct_http_query(
        self,
        sql: str,
        cluster_name: str | None = None,
    ) -> dict:
        """直接通过 HTTP 调用 Houyi（fallback）"""
        import httpx

        base_url = os.getenv("HOUYI_BASE_URL", "http://houyi.lcops.xyz")
        cookie = os.getenv("HOUYI_COOKIE", "")

        if not cookie:
            return {
                "success": False,
                "data": [],
                "error": "HOUYI_COOKIE not configured",
                "row_count": 0,
                "cluster": cluster_name or self.default_cluster,
            }

        async with httpx.AsyncClient(timeout=self.query_timeout) as client:
            # 先获取集群列表
            # ... 实际调用逻辑

            return {
                "success": False,
                "data": [],
                "error": "Direct HTTP query not implemented, use MCP tools",
                "row_count": 0,
                "cluster": cluster_name or self.default_cluster,
            }

    def _parse_mcp_result(self, raw_result: Any) -> dict:
        """解析 MCP 工具返回结果"""
        if isinstance(raw_result, dict):
            if "normalized" in raw_result:
                # Houyi MCP 返回格式
                normalized = raw_result["normalized"]
                return {
                    "success": True,
                    "data": normalized if isinstance(normalized, list) else [normalized],
                    "error": None,
                    "row_count": len(normalized) if isinstance(normalized, list) else 1,
                    "cluster": raw_result.get("cluster", self.default_cluster),
                }
            elif "data" in raw_result:
                return {
                    "success": True,
                    "data": raw_result["data"],
                    "error": raw_result.get("error"),
                    "row_count": len(raw_result["data"]),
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
        """
        按业务 ID 查询表数据。

        Args:
            table: 表名
            id_field: ID 字段名
            id_value: ID 值
            columns: 要查询的列（默认 *）
            cluster_name: 数据库集群

        Returns:
            查询结果

        Example:
            >>> tool.query_by_business_id(
            ...     table="ace_patients_visit_order",
            ...     id_field="id",
            ...     id_value=199830,
            ...     columns=["id", "diaphragm_code", "status"]
            ... )
        """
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
        """
        验证字段值是否符合预期。

        Args:
            table: 表名
            id_field: ID 字段名
            id_value: ID 值
            field: 要验证的字段名
            expected_value: 预期值

        Returns:
            {
                "success": bool,
                "actual_value": Any,
                "expected_value": Any,
                "match": bool,
                "error": str | None,
            }

        Example:
            >>> tool.verify_field_value(
            ...     table="ace_patients_visit_order",
            ...     id_field="id",
            ...     id_value=199830,
            ...     field="diaphragm_code",
            ...     expected_value="5KS"
            ... )
            {'success': True, 'actual_value': '5KS', 'expected_value': '5KS', 'match': True}
        """
        result = await self.query_by_business_id(
            table=table,
            id_field=id_field,
            id_value=id_value,
            columns=[field],
            cluster_name=cluster_name,
        )

        if not result["success"]:
            return {
                "success": False,
                "actual_value": None,
                "expected_value": expected_value,
                "match": False,
                "error": result["error"],
            }

        if not result["data"]:
            return {
                "success": False,
                "actual_value": None,
                "expected_value": expected_value,
                "match": False,
                "error": "No data found",
            }

        actual_value = result["data"][0].get(field)
        match = actual_value == expected_value

        return {
            "success": True,
            "actual_value": actual_value,
            "expected_value": expected_value,
            "match": match,
            "error": None,
        }

    async def query_order_info(
        self,
        order_id: int,
        cluster_name: str | None = None,
    ) -> dict:
        """
        查询订单基本信息（便捷方法）。

        Args:
            order_id: 订单 ID
            cluster_name: 数据库集群

        Returns:
            订单信息
        """
        return await self.query_by_business_id(
            table="ace_patients_visit_order",
            id_field="id",
            id_value=order_id,
            columns=[
                "id",
                "diaphragm_code",
                "status",
                "patient_id",
                "create_time",
                "update_time",
            ],
            cluster_name=cluster_name,
        )

    async def list_available_clusters(self) -> list[dict]:
        """
        列出可用的数据库集群。

        Returns:
            集群列表
        """
        # 调用 MCP 工具
        try:
            result = await self._call_mcp_list_clusters()
            return result
        except Exception as e:
            return [{"error": str(e)}]

    async def _call_mcp_list_clusters(self) -> list[dict]:
        """调用 MCP 工具列出集群"""
        # 使用全局 MCP 工具
        if self._mcp_tools and "list_clusters" in self._mcp_tools:
            return await self._mcp_tools["list_clusters"]()
        return []


def create_houyi_tool(
    default_cluster: str = "MES",
    query_timeout: int = 30,
) -> HouyiTool:
    """创建 Houyi 工具实例"""
    return HouyiTool(default_cluster, query_timeout)