from __future__ import annotations

import re

from models.support_diagnosis_models import InvestigationCase, SupportDiagnosisRequest


class CaseBuilder:
    JIRA_PATTERN = re.compile(r"\b[A-Z][A-Z0-9]+-\d+\b")
    API_PATTERN = re.compile(r"/[A-Za-z0-9_./{}:-]+")
    TIME_PATTERNS = [
        re.compile(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}\s+\d{1,2}:\d{2}(?:\s*[~-]\s*\d{1,2}:\d{2})?"),
        re.compile(r"\d{1,2}:\d{2}\s*[~-]\s*\d{1,2}:\d{2}"),
        re.compile(r"(?:今天|昨日|昨天|前天|刚才|最近|上午|下午|晚上|凌晨)[^，,。；;\n]{0,30}"),
    ]
    NAMED_KEYS = [
        "traceId", "trace_id", "requestId", "request_id", "TID", "tid",
        "patientId", "patient_id", "患者ID", "orderId", "order_id", "订单ID", "订单号",
        "visitId", "visit_id", "就诊ID", "workOrderId", "工单ID", "taskId", "任务ID",
    ]
    ERROR_KEYWORDS = [
        "MysqlDataTruncation", "Data too long", "Error updating database", "Exception",
        "timeout", "failed", "报错", "异常", "失败", "超时", "状态不一致",
    ]
    FIELD_PATTERN = re.compile(r"\b[a-z][a-z0-9_]{3,}\b")

    def build(self, request: SupportDiagnosisRequest) -> InvestigationCase:
        text = request.message or ""
        entities: dict[str, str] = {}

        jira = self.JIRA_PATTERN.search(text)
        if jira:
            entities["jira_key"] = jira.group(0)

        time_window = self._extract_time_window(text)
        if time_window:
            entities["time_window"] = time_window

        for key in self.NAMED_KEYS:
            value = self._extract_named_value(text, key)
            if value:
                normalized = self._normalize_key(key)
                entities[normalized] = value

        api_paths = self.API_PATTERN.findall(text)
        if api_paths:
            entities["api_path"] = api_paths[0]

        error_keywords = [keyword for keyword in self.ERROR_KEYWORDS if keyword.lower() in text.lower()]
        if error_keywords:
            entities["error_type"] = ", ".join(error_keywords)

        fields = self._extract_fields(text)
        if fields:
            entities["field"] = fields[0]
            if len(fields) > 1:
                entities["keywords"] = ", ".join(fields[:8])

        missing = self._missing_slots(text, entities, time_window)
        symptom = text.strip()[:500] if text.strip() else ""

        return InvestigationCase(
            source=request.source,
            user_input=text,
            symptom=symptom,
            time_window=time_window,
            entities=entities,
            missing_slots=missing,
            stage="case_built" if not missing else "need_more_info",
            next_action="retrieve_cases" if not missing else "ask_user",
        )

    def _extract_time_window(self, text: str) -> str:
        for pattern in self.TIME_PATTERNS:
            match = pattern.search(text)
            if match:
                return match.group(0).strip()
        return ""

    def _extract_named_value(self, text: str, key: str) -> str:
        patterns = [
            rf"{re.escape(key)}\s*[:=：]\s*([A-Za-z0-9_.:-]+)",
            rf"{re.escape(key)}\s*([A-Za-z0-9_.:-]+)",
        ]
        for pattern in patterns:
            match = re.search(pattern, text, flags=re.IGNORECASE)
            if match:
                return match.group(1)
        return ""

    def _extract_fields(self, text: str) -> list[str]:
        ignored = {"traceid", "requestid", "patientid", "orderid", "visitid", "mysql", "data", "column", "for"}
        fields = []
        for value in self.FIELD_PATTERN.findall(text):
            lower = value.lower()
            if lower in ignored or lower.isdigit():
                continue
            if "_" in value or lower in {"clinicalsituation"}:
                fields.append(value)
        if "clinicalSituation" in text and "clinicalSituation" not in fields:
            fields.insert(0, "clinicalSituation")
        return list(dict.fromkeys(fields))

    def _missing_slots(self, text: str, entities: dict[str, str], time_window: str) -> list[str]:
        missing = []
        if not time_window:
            missing.append("time_window")
        if not any(k in entities for k in ("patient_id", "order_id", "visit_id", "trace_id", "request_id", "api_path", "jira_key")):
            missing.append("business_anchor")
        if not (entities.get("error_type") or entities.get("field") or any(word in text for word in ("报错", "异常", "失败"))):
            missing.append("error_message")
        return missing

    def _normalize_key(self, key: str) -> str:
        mapping = {
            "traceId": "trace_id", "requestId": "request_id", "TID": "trace_id", "tid": "trace_id",
            "patientId": "patient_id", "患者ID": "patient_id",
            "orderId": "order_id", "订单ID": "order_id", "订单号": "order_id",
            "visitId": "visit_id", "就诊ID": "visit_id",
            "workOrderId": "work_order_id", "工单ID": "work_order_id",
            "taskId": "task_id", "任务ID": "task_id",
        }
        return mapping.get(key, key)


