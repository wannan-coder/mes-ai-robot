from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from models.support_diagnosis_models import Evidence, InvestigationCase
from services.anchor_resolver import AnchorCandidate, AnchorResolver
from tools.houyi_tool import HouyiTool, create_houyi_tool
from tools.houyi_text_to_sql import ControlledTextToSQLVerifier


ALLOWED_TABLE_FIELDS: dict[str, set[str]] = {
    "ace_patients_visit": {"id", "patients_id", "clinical_situation"},
    "ace_patients_visit_order": {"id", "patients_id", "visit_id", "order_status", "created_at", "updated_at", "diaphragm_code"},
    "ace_patients": {"id", "name"},
}

FIELD_ALIASES: dict[str, tuple[str, str]] = {
    "baseinfo.clinicalsituation": ("ace_patients_visit", "clinical_situation"),
    "clinicalsituation": ("ace_patients_visit", "clinical_situation"),
    "clinical_situation": ("ace_patients_visit", "clinical_situation"),
}


def resolve_houyi_field(field: str) -> tuple[str, str] | None:
    normalized = str(field or "").strip().strip("`'\"").replace("_", "_").lower()
    return FIELD_ALIASES.get(normalized)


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
        return self.sql.format(**{key: self._sanitize_value(key, value) for key, value in params.items()})

    def _validate_identifiers(self, params: dict[str, Any]) -> None:
        table = params.get("table")
        if table is not None and table not in ALLOWED_TABLE_FIELDS:
            raise ValueError(f"Table is not allowed: {table}")
        allowed_fields = ALLOWED_TABLE_FIELDS.get(str(table), set()) if table else set().union(*ALLOWED_TABLE_FIELDS.values())
        for key in ("field", "id_field"):
            value = params.get(key)
            if value is not None and value not in allowed_fields:
                raise ValueError(f"Field is not allowed: {value}")
        for key in ("patient_id", "order_id", "visit_id", "id_value"):
            value = params.get(key)
            if value is not None and not str(value).isdigit():
                raise ValueError(f"Numeric identifier is invalid: {key}")
        for key in ("patient_name", "register_no"):
            value = params.get(key)
            if value is not None and any(token in str(value) for token in (";", "--", "/*", "*/")):
                raise ValueError(f"Unsafe template param: {key}")

    def _sanitize_value(self, key: str, value: Any) -> Any:
        if key in {"table", "field", "id_field"}:
            return value
        if isinstance(value, str):
            return value.replace("'", "''").strip()
        return value


TEMPLATES: dict[str, HouyiQueryTemplate] = {
    "patient_by_name": HouyiQueryTemplate(
        name="patient_by_name",
        required_params=("patient_name",),
        sql="SELECT id, name FROM ace_patients WHERE name = '{patient_name}' LIMIT 10",
    ),
    "patients_by_name": HouyiQueryTemplate(
        name="patients_by_name",
        required_params=("patient_name",),
        sql="SELECT id, name FROM ace_patients WHERE name = '{patient_name}' LIMIT 10",
    ),
    "visit_by_patient_id": HouyiQueryTemplate(
        name="visit_by_patient_id",
        required_params=("patient_id",),
        sql="SELECT id, patients_id, clinical_situation FROM ace_patients_visit WHERE patients_id = {patient_id}",
    ),
    "visit_field_length_by_patient_id": HouyiQueryTemplate(
        name="visit_field_length_by_patient_id",
        required_params=("field", "patient_id"),
        sql="SELECT id, patients_id, CHAR_LENGTH({field}) AS field_length, {field} FROM ace_patients_visit WHERE patients_id = {patient_id} ORDER BY id DESC LIMIT 5",
    ),
    "visit_field_length_by_visit_id": HouyiQueryTemplate(
        name="visit_field_length_by_visit_id",
        required_params=("field", "visit_id"),
        sql="SELECT id, patients_id, CHAR_LENGTH({field}) AS field_length, {field} FROM ace_patients_visit WHERE id = {visit_id}",
    ),
    "recent_visits_by_patient_id": HouyiQueryTemplate(
        name="recent_visits_by_patient_id",
        required_params=("patient_id",),
        sql="SELECT id, patients_id, clinical_situation FROM ace_patients_visit WHERE patients_id = {patient_id} ORDER BY id DESC LIMIT 5",
    ),
    "orders_by_patient_id": HouyiQueryTemplate(
        name="orders_by_patient_id",
        required_params=("patient_id",),
        sql="SELECT id, patients_id, visit_id, order_status, created_at FROM ace_patients_visit_order WHERE patients_id = {patient_id}",
    ),
    "orders_by_patient_id_recent": HouyiQueryTemplate(
        name="orders_by_patient_id_recent",
        required_params=("patient_id",),
        sql="SELECT id, patients_id, visit_id, order_status, created_at FROM ace_patients_visit_order WHERE patients_id = {patient_id} ORDER BY created_at DESC LIMIT 10",
    ),
    "order_by_register_no": HouyiQueryTemplate(
        name="order_by_register_no",
        required_params=("register_no",),
        sql="SELECT id, patients_id, visit_id, order_status, created_at, updated_at FROM ace_patients_visit_order WHERE diaphragm_code = '{register_no}' ORDER BY created_at DESC LIMIT 10",
    ),
    "order_status_by_order_id": HouyiQueryTemplate(
        name="order_status_by_order_id",
        required_params=("order_id",),
        sql="SELECT id, patients_id, visit_id, order_status, created_at, updated_at FROM ace_patients_visit_order WHERE id = {order_id}",
    ),
    "visit_field_length_by_order_id": HouyiQueryTemplate(
        name="visit_field_length_by_order_id",
        required_params=("field", "order_id"),
        sql=(
            "SELECT o.id AS order_id, o.patients_id, o.visit_id, "
            "CHAR_LENGTH(v.{field}) AS field_length, v.{field} "
            "FROM ace_patients_visit_order o "
            "LEFT JOIN ace_patients_visit v ON v.id = o.visit_id "
            "WHERE o.id = {order_id}"
        ),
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
        self.text_to_sql_verifier = ControlledTextToSQLVerifier(houyi_tool=self.houyi_tool)
        self.anchor_resolver = AnchorResolver()
        self.anchor_resolution_enabled = os.getenv("HOUYI_ANCHOR_RESOLUTION_ENABLED", "true").lower() in {"1", "true", "yes", "on"}

    async def execute_template(self, template_name: str, params: dict[str, Any], allow_sql: bool = False) -> Evidence:
        template = TEMPLATES.get(template_name)
        if not template:
            return Evidence(type="gap", source="Houyi", summary="Unknown Houyi SQL template", content={"reason_code": "sql_template_missing", "template": template_name}, confidence=0.0)
        try:
            sql = template.render(params)
        except ValueError as exc:
            return Evidence(type="gap", source="Houyi", summary="Invalid Houyi template params", content={"reason_code": "sql_template_missing", "error": str(exc)}, confidence=0.0)

        if not allow_sql:
            return Evidence(type="gap", source="Houyi", summary="Houyi SQL execution disabled", content={"reason_code": "sql_disabled", "template": template_name}, confidence=0.0)

        result = await self.houyi_tool.execute_safe_query(sql)
        if not result.get("success", False):
            reason_code = "sql_auth_failed" if self._is_auth_error(str(result.get("error") or "")) else "sql_query_failed"
            return Evidence(type="gap", source="Houyi", summary="Houyi SQL execution failed", content={"reason_code": reason_code, **result}, confidence=0.0)
        reason_code = "sql_success" if int(result.get("row_count") or 0) > 0 else "sql_no_rows"
        summary = f"Houyi template {template_name} executed" if reason_code == "sql_success" else f"Houyi template {template_name} returned no rows"
        evidence_type = "sql" if reason_code == "sql_success" else "gap"
        confidence = 0.8 if reason_code == "sql_success" else 0.25
        diagnostic_content = self._diagnostic_content(template_name, result) if reason_code == "sql_success" else {}
        return Evidence(
            type=evidence_type,
            source="Houyi",
            summary=summary,
            content={"reason_code": reason_code, "template": template_name, **diagnostic_content, **result},
            confidence=confidence,
        )

    def _is_auth_error(self, error: str) -> bool:
        lower = error.lower()
        return "not authenticated" in lower or "login" in lower or "cookie" in lower

    def _diagnostic_content(self, template_name: str, result: dict[str, Any]) -> dict[str, Any]:
        if not template_name.startswith("visit_field_length_by_"):
            if template_name in {"order_status_by_order_id", "orders_by_patient_id", "orders_by_patient_id_recent", "recent_visits_by_patient_id", "visit_by_patient_id"}:
                return {
                    "diagnostic_scope": "business_observation",
                    "root_cause_confirmed": False,
                    "interpretation_guardrail": "This SQL observes current business data only; it does not by itself prove the failure root cause.",
                }
            return {}
        return {
            "diagnostic_scope": "field_length_observation",
            "root_cause_confirmed": False,
            "interpretation_guardrail": (
                "This template observes the current field length only; it does not by itself prove "
                "that the failed request payload exceeded the database column capacity."
            ),
        }

    async def execute_text_to_sql(self, case: InvestigationCase, allow_sql: bool = False) -> list[Evidence]:
        return await self.text_to_sql_verifier.execute(case, allow_sql=allow_sql)

    async def resolve_anchor(self, case: InvestigationCase, anchors: list[AnchorCandidate] | None = None, allow_sql: bool = False) -> list[Evidence]:
        if not allow_sql:
            return [Evidence(type="gap", source="Houyi", summary="Houyi anchor resolution disabled", content={"reason_code": "sql_disabled"}, confidence=0.0)]
        if not self.anchor_resolution_enabled:
            return [Evidence(type="gap", source="Houyi", summary="Houyi anchor resolution disabled by config", content={"reason_code": "sql_anchor_resolution_disabled"}, confidence=0.0)]
        anchors = anchors if anchors is not None else self.anchor_resolver.resolve_from_case(case)
        for anchor in anchors:
            if anchor.name == "patient_name":
                evidence = await self.execute_template("patients_by_name", {"patient_name": anchor.value}, allow_sql=True)
                return [self._as_anchor_evidence(evidence, "candidate_resolution", "根据患者姓名解析候选患者")]
            if anchor.name == "register_no":
                evidence = await self.execute_template("order_by_register_no", {"register_no": anchor.value}, allow_sql=True)
                return [self._as_anchor_evidence(evidence, "anchor_resolution", "根据门诊流水号解析候选订单")]
        return [Evidence(type="gap", source="Houyi", summary="No usable natural-language anchor for Houyi", content={"reason_code": "sql_template_not_applicable"}, confidence=0.0)]

    async def observe_business(self, case: InvestigationCase, allow_sql: bool = False) -> list[Evidence]:
        if case.entities.get("order_id"):
            return [await self.execute_template("order_status_by_order_id", {"order_id": case.entities["order_id"]}, allow_sql=allow_sql)]
        if case.entities.get("patient_id"):
            return [await self.execute_template("orders_by_patient_id_recent", {"patient_id": case.entities["patient_id"]}, allow_sql=allow_sql)]
        if case.entities.get("visit_id"):
            return [await self.execute_template("visit_field_length_by_visit_id", {"visit_id": case.entities["visit_id"], "field": case.entities.get("field") or "clinical_situation"}, allow_sql=allow_sql)]
        return [Evidence(type="gap", source="Houyi", summary="No business id is available for Houyi observation", content={"reason_code": "sql_template_not_applicable"}, confidence=0.0)]

    def _as_anchor_evidence(self, evidence: Evidence, scope: str, summary: str) -> Evidence:
        if evidence.type == "gap":
            return evidence
        evidence.summary = summary
        evidence.content["diagnostic_scope"] = scope
        evidence.content["root_cause_confirmed"] = False
        evidence.confidence = min(evidence.confidence, 0.45)
        return evidence
