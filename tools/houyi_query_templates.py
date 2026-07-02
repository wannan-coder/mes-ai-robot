from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from models.support_diagnosis_models import Evidence
from tools.houyi_tool import HouyiTool, create_houyi_tool


ALLOWED_TABLE_FIELDS: dict[str, set[str]] = {
    "ace_patients_visit": {"id", "patients_id", "clinical_situation"},
    "ace_patients_visit_order": {"id", "patient_id", "status", "create_time", "update_time", "diaphragm_code"},
    "ace_patients": {"id", "name"},
}


@dataclass(frozen=True)
class HouyiQueryTemplate:
    name: str
    required_params: tuple[str, ...]
    sql: str

    def render(self, params: dict[str, Any]) -> str:
        missing = [key for key in self.required_params if key not in params or params[key] in (None, "")]
        if missing:
            raise ValueError(f"Missing template params: {', '.join(missing)}")
        self._validate_identifiers(params)
        return self.sql.format(**params)

    def _validate_identifiers(self, params: dict[str, Any]) -> None:
        table = params.get("table")
        if table is not None and table not in ALLOWED_TABLE_FIELDS:
            raise ValueError(f"Table is not allowed: {table}")
        allowed_fields = ALLOWED_TABLE_FIELDS.get(str(table), set()) if table else set().union(*ALLOWED_TABLE_FIELDS.values())
        for key in ("field", "id_field"):
            value = params.get(key)
            if value is not None and value not in allowed_fields:
                raise ValueError(f"Field is not allowed: {value}")


TEMPLATES: dict[str, HouyiQueryTemplate] = {
    "patient_by_name": HouyiQueryTemplate(
        name="patient_by_name",
        required_params=("patient_name",),
        sql="SELECT id, name FROM ace_patients WHERE name = '{patient_name}'",
    ),
    "visit_by_patient_id": HouyiQueryTemplate(
        name="visit_by_patient_id",
        required_params=("patient_id",),
        sql="SELECT id, patients_id, clinical_situation FROM ace_patients_visit WHERE patients_id = {patient_id}",
    ),
    "orders_by_patient_id": HouyiQueryTemplate(
        name="orders_by_patient_id",
        required_params=("patient_id",),
        sql="SELECT id, patient_id, status, create_time FROM ace_patients_visit_order WHERE patient_id = {patient_id}",
    ),
    "field_length_check": HouyiQueryTemplate(
        name="field_length_check",
        required_params=("table", "field", "id_field", "id_value"),
        sql="SELECT {id_field}, CHAR_LENGTH({field}) AS field_length, {field} FROM {table} WHERE {id_field} = {id_value}",
    ),
}


class HouyiSQLVerifier:
    def __init__(self, houyi_tool: HouyiTool | None = None) -> None:
        self.houyi_tool = houyi_tool or create_houyi_tool()

    async def execute_template(self, template_name: str, params: dict[str, Any], allow_sql: bool = False) -> Evidence:
        template = TEMPLATES.get(template_name)
        if not template:
            return Evidence(type="gap", source="Houyi", summary="Unknown Houyi SQL template", content={"template": template_name}, confidence=0.0)
        try:
            sql = template.render(params)
        except ValueError as exc:
            return Evidence(type="gap", source="Houyi", summary="Invalid Houyi template params", content={"error": str(exc)}, confidence=0.0)

        if not allow_sql:
            return Evidence(type="gap", source="Houyi", summary="Houyi SQL execution disabled", content={"template": template_name}, confidence=0.0)

        result = await self.houyi_tool.execute_safe_query(sql)
        if not result.get("success", False):
            return Evidence(type="gap", source="Houyi", summary="Houyi SQL execution failed", content=result, confidence=0.0)
        return Evidence(type="sql", source="Houyi", summary=f"Houyi template {template_name} executed", content={"template": template_name, **result}, confidence=0.8)
