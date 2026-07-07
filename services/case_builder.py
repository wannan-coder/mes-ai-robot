from __future__ import annotations

import re

from models.support_diagnosis_models import ClueValue, ExtractedClues, InvestigationCase, SupportDiagnosisRequest, TimeWindow


class CaseBuilder:
    JIRA_PATTERN = re.compile(r"\b[A-Z][A-Z0-9]+-\d+\b")
    API_PATTERN = re.compile(r"/[A-Za-z0-9_./{}:-]+")
    SERVICE_PATTERN = re.compile(r"\b(?:ares|ops|mes|dentalx|applog)[-][A-Za-z0-9-]+\b", re.IGNORECASE)
    API_NAME_PATTERN = re.compile(r"\b[a-z][A-Za-z0-9]*(?:[A-Z][A-Za-z0-9]*)+\b")
    TIME_PATTERNS = [
        re.compile(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}\s+\d{1,2}:\d{2}(?:\s*[~-]\s*\d{1,2}:\d{2})?"),
        re.compile(r"\d{1,2}:\d{2}\s*[~-]\s*\d{1,2}:\d{2}"),
        re.compile(r"最近\s*(?:半|[0-9一二两三四五六七八九十]+)\s*(?:分钟|小时|天)"),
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
    PATIENT_NAME_PATTERN = re.compile(r"(?:患者(?:姓名)?|病人(?:姓名)?|客户(?:姓名)?)\s*[:=：]?\s*([\u4e00-\u9fa5]{2,8})")
    PHONE_SUFFIX_PATTERN = re.compile(r"(?:手机号|手机|电话)(?:后四位|尾号|后4位)?\s*[:=：]?\s*(\d{4,11})")
    REGISTER_NO_PATTERN = re.compile(r"(?:门诊流水号|流水号|登记号|registerNo|register_no)\s*[:=：]?\s*([A-Za-z0-9_.-]+)", re.IGNORECASE)
    ORG_PATTERN = re.compile(r"(?:机构|门店|医院|诊所)\s*[:=：]?\s*([\u4e00-\u9fa5A-Za-z0-9_-]{2,30})")
    DOCTOR_PATTERN = re.compile(r"(?:医生|医师)\s*[:=：]?\s*([\u4e00-\u9fa5]{2,8})")
    ERROR_KEYWORDS = [
        "MysqlDataTruncation", "Data too long", "Error updating database", "Exception",
        "timeout", "failed", "报错", "异常", "失败", "超时", "状态不一致",
    ]
    EXTERNAL_SERVICE_ALIASES = {
        "顺丰": ("顺丰", "shunfeng", "sfexpress", "sf express", "sf"),
    }
    FIELD_PATTERN = re.compile(r"\b[a-z][A-Za-z0-9_]*(?:\.[a-zA-Z][A-Za-z0-9_]*)?\b")
    FIELD_ALIASES = {
        "baseinfo.clinicalsituation": "clinical_situation",
        "clinicalSituation".lower(): "clinical_situation",
        "clinical_situation": "clinical_situation",
    }
    LOG_PATH_PREFIXES = ("fields.", "kubernetes.", "json.", "labels.")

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

        business_text_clues = self._extract_business_text_clues(text)
        entities.update({key: value for key, value in business_text_clues.items() if value and key not in entities})

        api_paths = self.API_PATTERN.findall(text)
        if api_paths:
            entities["api_path"] = api_paths[0]

        services = self._extract_services(text)
        if services:
            entities["service"] = services[0]

        api_names = self._extract_api_names(text)
        if api_names:
            entities["api_name"] = api_names[0]
            if len(api_names) > 1:
                entities["api_names"] = ", ".join(api_names[:8])

        error_keywords = [keyword for keyword in self.ERROR_KEYWORDS if keyword.lower() in text.lower()]
        if error_keywords:
            entities["error_type"] = ", ".join(error_keywords)

        external_services = self._extract_external_services(text)
        if external_services:
            entities["external_service"] = external_services[0]

        problem_families = self._problem_families(entities, error_keywords, services, api_names, external_services)
        if problem_families:
            entities["problem_family"] = problem_families[0]

        fields = self._extract_fields(text)
        if fields:
            entities["field"] = fields[0]
            if len(fields) > 1:
                entities["keywords"] = ", ".join(fields[:8])

        missing = self._missing_slots(text, entities, time_window)
        symptom = text.strip()[:500] if text.strip() else ""

        clues = self._build_clues(
            entities,
            time_window,
            error_keywords,
            fields,
            api_paths,
            services,
            api_names,
            external_services,
            problem_families,
            business_text_clues,
        )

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
        ignored = {
            "traceid", "requestid", "patientid", "orderid", "visitid", "mysql", "data", "column", "for",
            "timeout", "threshold", "applog", "ares", "api",
        }
        fields = []
        for value in self.FIELD_PATTERN.findall(text):
            lower = value.lower()
            if lower in ignored or lower.isdigit():
                continue
            if any(lower.startswith(prefix) for prefix in self.LOG_PATH_PREFIXES):
                continue
            normalized = self.FIELD_ALIASES.get(lower)
            if normalized:
                fields.append(normalized)
                continue
            if "_" in value and "." not in value:
                fields.append(value)
        if "clinicalSituation" in text and "clinicalSituation" not in fields:
            fields.insert(0, "clinical_situation")
        return list(dict.fromkeys(fields))

    def _extract_services(self, text: str) -> list[str]:
        services = [match.group(0) for match in self.SERVICE_PATTERN.finditer(text)]
        normalized = []
        for service in services:
            value = service.strip().lower()
            if value.startswith("applog_"):
                value = value.removeprefix("applog_")
            normalized.append(value)
        return list(dict.fromkeys(normalized))

    def _extract_api_names(self, text: str) -> list[str]:
        ignored = {
            "patientId", "traceId", "requestId", "orderId", "visitId", "Data", "Exception",
            "clinicalSituation",
        }
        names = []
        for match in self.API_NAME_PATTERN.finditer(text):
            value = match.group(0)
            if value in ignored:
                continue
            if value.lower().endswith("id"):
                continue
            names.append(value)
        return list(dict.fromkeys(names))

    def _extract_external_services(self, text: str) -> list[str]:
        lower = text.lower()
        services: list[str] = []
        for canonical, aliases in self.EXTERNAL_SERVICE_ALIASES.items():
            if any(alias.lower() in lower for alias in aliases):
                services.append(canonical)
        return list(dict.fromkeys(services))

    def _extract_business_text_clues(self, text: str) -> dict[str, str]:
        clues: dict[str, str] = {}
        patient_name = self._first_group(self.PATIENT_NAME_PATTERN, text)
        if patient_name and patient_name not in {"患者ID", "患者编号"}:
            patient_name = self._clean_patient_name(patient_name)
        if patient_name and patient_name not in {"患者ID", "患者编号"}:
            clues["patient_name"] = patient_name
        phone = self._first_group(self.PHONE_SUFFIX_PATTERN, text)
        if phone:
            clues["phone_suffix"] = phone[-4:] if len(phone) > 4 else phone
        register_no = self._first_group(self.REGISTER_NO_PATTERN, text)
        if register_no and register_no.lower() not in {"接口", "生成", "超时"}:
            clues["register_no"] = self._clean_value(register_no)
        organization_name = self._first_group(self.ORG_PATTERN, text)
        if organization_name:
            clues["organization_name"] = organization_name
        doctor_name = self._first_group(self.DOCTOR_PATTERN, text)
        if doctor_name:
            clues["doctor_name"] = doctor_name
        return clues

    def _first_group(self, pattern: re.Pattern, text: str) -> str:
        match = pattern.search(text)
        return self._clean_value(match.group(1)) if match else ""

    def _clean_patient_name(self, value: str) -> str:
        cleaned = value
        for marker in ("今天", "昨天", "昨日", "前天", "上午", "下午", "晚上", "凌晨", "刚才", "最近"):
            index = cleaned.find(marker)
            if index >= 0:
                cleaned = cleaned[:index]
        return cleaned[:4] if len(cleaned) > 4 else cleaned

    def _problem_families(
        self,
        entities: dict[str, str],
        error_keywords: list[str],
        services: list[str],
        api_names: list[str],
        external_services: list[str],
    ) -> list[str]:
        errors = ",".join(error_keywords).lower()
        is_timeout = "timeout" in errors or "超时" in errors
        if is_timeout and services and api_names and external_services:
            return ["external_api_timeout"]
        return []

    def _missing_slots(self, text: str, entities: dict[str, str], time_window: str) -> list[str]:
        missing = []
        if not time_window:
            missing.append("time_window")
        has_service_api_anchor = bool(entities.get("service") and entities.get("api_name"))
        has_business_text_anchor = any(k in entities for k in ("patient_name", "phone_suffix", "register_no", "organization_name", "doctor_name"))
        if not any(k in entities for k in ("patient_id", "order_id", "visit_id", "trace_id", "request_id", "api_path", "jira_key")) and not has_service_api_anchor and not has_business_text_anchor:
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
        services: list[str],
        api_names: list[str],
        external_services: list[str],
        problem_families: list[str],
        business_text_clues: dict[str, str],
    ) -> ExtractedClues:
        clues = ExtractedClues(
            time_window=TimeWindow(raw=time_window, confidence="high" if time_window else "low"),
        )
        for key in ("trace_id", "request_id", "patient_id", "order_id", "visit_id", "work_order_id"):
            value = entities.get(key)
            if value:
                setattr(clues, key, ClueValue(value=value, source="rule", confidence="high", reason=f"matched {key} in user input"))
        weak_text_keys = ("patient_name", "phone_suffix", "organization_name", "doctor_name")
        for key in weak_text_keys:
            value = business_text_clues.get(key) or entities.get(key)
            if value:
                setattr(clues, key, ClueValue(value=value, source="rule", confidence="medium", reason=f"matched weak business anchor {key}"))
        register_no = business_text_clues.get("register_no") or entities.get("register_no")
        if register_no:
            clues.register_no = ClueValue(value=register_no, source="rule", confidence="medium", reason="matched register number")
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
        clues.service_candidates = [
            ClueValue(value=value, source="rule", confidence="high", reason="matched service candidate")
            for value in services
        ]
        clues.external_services = [
            ClueValue(value=value, source="rule", confidence="high", reason="matched external service alias")
            for value in external_services
        ]
        clues.problem_families = [
            ClueValue(value=value, source="rule", confidence="high", reason="matched structured problem family")
            for value in problem_families
        ]
        clues.api_names = [
            ClueValue(value=value, source="rule", confidence="high", reason="matched api or method name")
            for value in api_names
        ]
        raw_values = [*services, *api_names, *external_services, *problem_families]
        clues.raw_terms = [
            ClueValue(value=value, source="rule", confidence="medium", reason="matched raw search term")
            for value in list(dict.fromkeys(raw_values))
        ]
        if entities.get("trace_id") and entities.get("patient_id") == entities.get("trace_id"):
            clues.warnings.append("trace_id equals patient_id; verify user supplied a real trace identifier")
        return clues


