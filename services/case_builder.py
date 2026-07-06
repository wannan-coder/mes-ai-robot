from __future__ import annotations

import re

from models.support_diagnosis_models import ClueValue, ExtractedClues, InvestigationCase, SupportDiagnosisRequest, TimeWindow


class CaseBuilder:
    JIRA_PATTERN = re.compile(r"\b[A-Z][A-Z0-9]+-\d+\b")
    API_PATTERN = re.compile(r"/[A-Za-z0-9_./{}:-]+")
    TIME_PATTERNS = [
        re.compile(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}\s+\d{1,2}:\d{2}(?:\s*[~-]\s*\d{1,2}:\d{2})?"),
        re.compile(r"\d{1,2}:\d{2}\s*[~-]\s*\d{1,2}:\d{2}"),
        re.compile(r"(?:今天|昨日|昨天|前天)(?:上午|下午|晚上|凌晨)?"),
        re.compile(r"(?:上午|下午|晚上|凌晨)(?:\s*\d{1,2}(?:点|:\d{2})?)?"),
        re.compile(r"(?:刚才|现在|最近(?:\s*\d+\s*(?:分钟|小时|天))?)"),
    ]
    KEY_ALIASES = {
        "trace_id": ("traceId", "trace_id", "TID", "tid"),
        "request_id": ("requestId", "request_id"),
        "patient_id": ("patientId", "patient_id", "患者ID"),
        "order_id": ("orderId", "order_id", "订单ID", "订单号"),
        "visit_id": ("visitId", "visit_id", "就诊ID"),
        "work_order_id": ("workOrderId", "work_order_id", "工单ID"),
        "task_id": ("taskId", "task_id", "任务ID"),
    }
    BUSINESS_ID_KEYS = {"patient_id", "order_id", "visit_id", "work_order_id", "task_id"}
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

        for normalized, aliases in self.KEY_ALIASES.items():
            value = self._extract_named_value(text, aliases, allow_adjacent_digits=normalized in self.BUSINESS_ID_KEYS)
            if value:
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

        clues = self._build_clues(entities, time_window, error_keywords, fields, api_paths)

        return InvestigationCase(
            source=request.source,
            user_input=text,
            symptom=symptom,
            time_window=time_window,
            entities=entities,
            clues=clues,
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

    def _extract_named_value(self, text: str, aliases: tuple[str, ...], allow_adjacent_digits: bool = False) -> str:
        for alias in aliases:
            escaped = re.escape(alias)
            patterns = [
                rf"(?<![A-Za-z0-9_]){escaped}\s*[:=：]\s*([A-Za-z0-9_.-]+)",
            ]
            if allow_adjacent_digits:
                patterns.append(rf"(?<![A-Za-z0-9_]){escaped}\s*([0-9]+)(?![A-Za-z0-9_])")
            for pattern in patterns:
                match = re.search(pattern, text, flags=re.IGNORECASE)
                if match:
                    return self._clean_value(match.group(1))
        return ""

    def _clean_value(self, value: str) -> str:
        return value.strip().strip("`'\"").rstrip(".,，。;；:：)】]")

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

    def _build_clues(
        self,
        entities: dict[str, str],
        time_window: str,
        error_keywords: list[str],
        fields: list[str],
        api_paths: list[str],
    ) -> ExtractedClues:
        clues = ExtractedClues(
            time_window=TimeWindow(raw=time_window, confidence="high" if time_window else "low"),
        )
        for key in ("trace_id", "request_id", "patient_id", "order_id", "visit_id", "work_order_id"):
            value = entities.get(key)
            if value:
                setattr(clues, key, ClueValue(value=value, source="rule", confidence="high", reason=f"matched {key} in user input"))
        clues.error_keywords = [
            ClueValue(value=value, source="rule", confidence="high", reason="matched error keyword")
            for value in error_keywords
        ]
        clues.fields = [
            ClueValue(value=value, source="rule", confidence="high", reason="matched field-like token")
            for value in fields
        ]
        clues.api_paths = [
            ClueValue(value=value, source="rule", confidence="high", reason="matched api path")
            for value in api_paths
        ]
        if entities.get("trace_id") and entities.get("patient_id") == entities.get("trace_id"):
            clues.warnings.append("trace_id equals patient_id; verify user supplied a real trace identifier")
        return clues


