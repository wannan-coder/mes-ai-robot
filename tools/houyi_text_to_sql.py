from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any

from models.support_diagnosis_models import Evidence, InvestigationCase
from services.llm_summarizer import ChatCompletionClient, OpenAICompatibleChatClient
from tools.houyi_tool import HouyiTool, create_houyi_tool
from tools.sanitizer import sanitize_dict, sanitize_text


DEFAULT_ALLOWED_TABLES = {"ace_patients_visit", "ace_patients_visit_order", "ace_patients"}
BUSINESS_ANCHORS = ("patient_id", "order_id", "visit_id")


@dataclass
class HouyiTableSchema:
    table: str
    columns: dict[str, str] = field(default_factory=dict)


class HouyiSchemaInspector:
    """Controlled schema reader backed by SHOW COLUMNS/TABLES."""

    def __init__(self, houyi_tool: HouyiTool | None = None, allowed_tables: set[str] | None = None) -> None:
        self.houyi_tool = houyi_tool or create_houyi_tool()
        self.allowed_tables = set(allowed_tables or DEFAULT_ALLOWED_TABLES)
        self._table_cache: dict[str, HouyiTableSchema] = {}

    async def inspect_table(self, table: str) -> tuple[HouyiTableSchema | None, str]:
        table = self._clean_identifier(table)
        if table not in self.allowed_tables:
            return None, f"table_not_allowed:{table}"
        if table in self._table_cache:
            return self._table_cache[table], ""
        result = await self.houyi_tool.execute_metadata_query(f"SHOW COLUMNS FROM {table}")
        if not result.get("success"):
            return None, str(result.get("error") or "schema_query_failed")
        schema = self._parse_columns(table, result)
        self._table_cache[table] = schema
        return schema, ""

    async def show_tables_like(self, pattern: str) -> tuple[list[str], str]:
        safe_pattern = re.sub(r"[^A-Za-z0-9_%]", "", pattern or "")[:80]
        if not safe_pattern:
            return [], "invalid_table_pattern"
        result = await self.houyi_tool.execute_metadata_query(f"SHOW TABLES LIKE '{safe_pattern}'")
        if not result.get("success"):
            return [], str(result.get("error") or "table_query_failed")
        tables = []
        for row in result.get("data") or []:
            value = row[0] if isinstance(row, list) and row else None
            if isinstance(row, dict):
                value = next(iter(row.values()), None)
            if isinstance(value, str) and value in self.allowed_tables:
                tables.append(value)
        return list(dict.fromkeys(tables)), ""

    def cached_schema(self) -> dict[str, dict[str, str]]:
        return {table: dict(schema.columns) for table, schema in self._table_cache.items()}

    def _parse_columns(self, table: str, result: dict[str, Any]) -> HouyiTableSchema:
        columns: dict[str, str] = {}
        result_columns = result.get("columns") or []
        for row in result.get("data") or []:
            field_name = None
            field_type = ""
            if isinstance(row, dict):
                field_name = row.get("Field") or row.get("field")
                field_type = str(row.get("Type") or row.get("type") or "")
            elif isinstance(row, list):
                if "Field" in result_columns and "Type" in result_columns:
                    field_name = row[result_columns.index("Field")]
                    field_type = str(row[result_columns.index("Type")])
                elif len(row) >= 2:
                    field_name = row[0]
                    field_type = str(row[1])
            if isinstance(field_name, str) and self._clean_identifier(field_name) == field_name:
                columns[field_name] = field_type
        return HouyiTableSchema(table=table, columns=columns)

    def _clean_identifier(self, value: str) -> str:
        return str(value or "").strip().strip("`")


class ControlledTextToSQLVerifier:
    """LLM-assisted SQL generation with schema and safety guardrails."""

    MAX_REPAIR_ATTEMPTS = 2
    DANGEROUS = re.compile(r"\b(INSERT|UPDATE|DELETE|DROP|CREATE|ALTER|TRUNCATE|GRANT|REVOKE|REPLACE)\b", re.IGNORECASE)

    def __init__(
        self,
        houyi_tool: HouyiTool | None = None,
        schema_inspector: HouyiSchemaInspector | None = None,
        client: ChatCompletionClient | None = None,
        enabled: bool | None = None,
    ) -> None:
        self.houyi_tool = houyi_tool or create_houyi_tool()
        self.schema_inspector = schema_inspector or HouyiSchemaInspector(self.houyi_tool)
        self.client = client or OpenAICompatibleChatClient(timeout_seconds=20)
        if enabled is None:
            enabled = os.getenv("HOUYI_TEXT_TO_SQL_ENABLED", "true").lower() in {"1", "true", "yes", "on"}
        self.enabled = enabled

    @property
    def configured(self) -> bool:
        return self.enabled and bool(getattr(self.client, "configured", True))

    async def execute(self, case: InvestigationCase, allow_sql: bool = False) -> list[Evidence]:
        if not allow_sql:
            return [self._gap("sql_disabled", "Houyi SQL execution disabled")]

        candidate_tables = await self._inspect_candidate_tables(case)
        if not any(case.entities.get(key) for key in BUSINESS_ANCHORS):
            evidence = self._schema_observation(case, candidate_tables)
            evidence.append(self._gap("sql_template_not_applicable", "No business id is available for Houyi data validation"))
            return evidence

        if not self.configured:
            return [self._gap("sql_text_to_sql_unavailable", "Text-to-SQL LLM is not configured")]

        attempts: list[dict[str, Any]] = []
        last_error = ""
        for attempt_no in range(self.MAX_REPAIR_ATTEMPTS + 1):
            plan = await self._generate_plan(case, candidate_tables, last_error, attempts)
            validation_error = self._validate_plan(plan, case, candidate_tables)
            if validation_error:
                attempts.append({"attempt": attempt_no + 1, "sql": plan.get("sql", ""), "error": validation_error})
                last_error = validation_error
                continue
            result = await self.houyi_tool.execute_safe_query(str(plan["sql"]))
            if result.get("success"):
                reason_code = "sql_text_to_sql_success" if int(result.get("row_count") or 0) > 0 else "sql_no_rows"
                evidence_type = "sql" if reason_code == "sql_text_to_sql_success" else "gap"
                return [Evidence(
                    type=evidence_type,
                    source="Houyi",
                    summary="Houyi controlled Text-to-SQL executed",
                    content={
                        "reason_code": reason_code,
                        "diagnostic_scope": "controlled_text_to_sql_observation",
                        "root_cause_confirmed": False,
                        "query_intent": plan.get("query_intent", ""),
                        "sql": plan.get("sql", ""),
                        "attempts": attempts,
                        **result,
                    },
                    confidence=0.7 if evidence_type == "sql" else 0.2,
                )]
            last_error = str(result.get("error") or "sql_query_failed")
            attempts.append({"attempt": attempt_no + 1, "sql": plan.get("sql", ""), "error": last_error})

        return [self._gap("sql_text_to_sql_failed", "Controlled Text-to-SQL failed", {"attempts": attempts})]

    async def _inspect_candidate_tables(self, case: InvestigationCase) -> dict[str, HouyiTableSchema]:
        tables = self._candidate_tables(case)
        schemas: dict[str, HouyiTableSchema] = {}
        for table in tables:
            schema, _ = await self.schema_inspector.inspect_table(table)
            if schema:
                schemas[table] = schema
        return schemas

    def _candidate_tables(self, case: InvestigationCase) -> list[str]:
        tables: list[str] = []
        if case.entities.get("order_id"):
            tables.append("ace_patients_visit_order")
        if case.entities.get("visit_id") or case.entities.get("patient_id") or case.entities.get("field"):
            tables.append("ace_patients_visit")
        if case.entities.get("patient_name"):
            tables.append("ace_patients")
        return list(dict.fromkeys(tables or ["ace_patients_visit", "ace_patients_visit_order"]))

    def _schema_observation(self, case: InvestigationCase, schemas: dict[str, HouyiTableSchema]) -> list[Evidence]:
        field_name = case.entities.get("field")
        observations = []
        for table, schema in schemas.items():
            if field_name and field_name in schema.columns:
                observations.append({"table": table, "field": field_name, "type": schema.columns[field_name]})
        if not observations:
            return []
        return [Evidence(
            type="sql",
            source="Houyi",
            summary="Houyi schema observed",
            content={
                "reason_code": "sql_schema_observed",
                "diagnostic_scope": "schema_observation",
                "root_cause_confirmed": False,
                "observations": observations,
            },
            confidence=0.3,
        )]

    async def _generate_plan(
        self,
        case: InvestigationCase,
        schemas: dict[str, HouyiTableSchema],
        last_error: str,
        attempts: list[dict[str, Any]],
    ) -> dict[str, Any]:
        messages = [
            {
                "role": "system",
                "content": (
                    "你是受控 Text-to-SQL 生成器。只输出 JSON，不要 Markdown。"
                    "JSON 字段必须包含 query_intent, sql, tables, fields, business_anchor, expected_meaning。"
                    "只能生成 SELECT；禁止 SELECT *；必须 LIMIT；只能使用给定 schema 的表和字段；"
                    "WHERE 必须使用当前 case 中的 patient_id/order_id/visit_id 之一。"
                ),
            },
            {
                "role": "user",
                "content": json.dumps({
                    "case": sanitize_dict({"user_input": case.user_input, "entities": case.entities}),
                    "schema": {table: schema.columns for table, schema in schemas.items()},
                    "last_error": last_error,
                    "attempts": attempts[-2:],
                }, ensure_ascii=False, default=str)[:8000],
            },
        ]
        raw = await self.client.complete(messages)
        return self._parse_json(raw)

    def _parse_json(self, raw: str) -> dict[str, Any]:
        text = sanitize_text(raw).strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            start = text.find("{")
            end = text.rfind("}")
            if start < 0 or end <= start:
                return {}
            try:
                data = json.loads(text[start:end + 1])
            except json.JSONDecodeError:
                return {}
        return data if isinstance(data, dict) else {}

    def _validate_plan(
        self,
        plan: dict[str, Any],
        case: InvestigationCase,
        schemas: dict[str, HouyiTableSchema],
    ) -> str:
        sql = str(plan.get("sql") or "").strip().rstrip(";")
        if not sql:
            return "missing_sql"
        if ";" in sql:
            return "multiple_statements_not_allowed"
        if not re.match(r"^\s*SELECT\s+", sql, re.IGNORECASE):
            return "only_select_allowed"
        if self.DANGEROUS.search(sql):
            return "dangerous_keyword"
        if re.search(r"\bSELECT\s+\*", sql, re.IGNORECASE):
            return "select_star_not_allowed"
        if not re.search(r"\bLIMIT\s+\d+\s*$", sql, re.IGNORECASE):
            return "limit_required"

        tables = [str(item) for item in plan.get("tables") or []]
        fields = [str(item) for item in plan.get("fields") or []]
        if not tables or not fields:
            return "tables_and_fields_required"
        for table in tables:
            if table not in schemas:
                return f"table_not_allowed:{table}"
        for field in fields:
            table, column = self._split_field(field, tables)
            if table not in schemas or column not in schemas[table].columns:
                return f"field_not_allowed:{field}"

        if not self._has_business_anchor(case, sql):
            return "business_anchor_required"
        return ""

    def _split_field(self, field: str, tables: list[str]) -> tuple[str, str]:
        value = field.strip().strip("`")
        if "." in value:
            table, column = value.split(".", 1)
            return table.strip("`"), column.strip("`")
        return (tables[0] if len(tables) == 1 else "", value)

    def _has_business_anchor(self, case: InvestigationCase, sql: str) -> bool:
        checks = {
            "patient_id": (("patients_id",), case.entities.get("patient_id")),
            "order_id": (("id",), case.entities.get("order_id")),
            "visit_id": (("visit_id", "id"), case.entities.get("visit_id")),
        }
        lowered = sql.lower()
        for _, (fields, value) in checks.items():
            if not value:
                continue
            for field in fields:
                if re.search(rf"\b{re.escape(field.lower())}\b\s*=\s*'?{re.escape(str(value).lower())}'?", lowered):
                    return True
        return False

    def _gap(self, reason_code: str, summary: str, extra: dict[str, Any] | None = None) -> Evidence:
        return Evidence(type="gap", source="Houyi", summary=summary, content={"reason_code": reason_code, **(extra or {})}, confidence=0.0)
