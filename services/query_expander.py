from __future__ import annotations

import json
import os
import re
from typing import Any

from models.support_diagnosis_models import ClueValue, InvestigationCase
from services.llm_summarizer import ChatCompletionClient, OpenAICompatibleChatClient
from tools.sanitizer import sanitize_dict, sanitize_text


class StructuredQueryExpander:
    """Bounded LLM fallback for search-term expansion.

    The expander is intentionally narrow: it can add candidate terms, aliases,
    API names, external services, and problem-family hints. It never accepts SQL,
    Elasticsearch DSL, or root-cause statements from the model.
    """

    ALLOWED_KEYS = {"keywords", "service_aliases", "external_services", "problem_families", "api_names"}
    ALLOWED_PROBLEM_FAMILIES = {"external_api_timeout"}
    MAX_ITEMS_PER_KEY = 8
    MAX_VALUE_LENGTH = 80
    REJECT_PATTERNS = (
        re.compile(r"\bselect\b|\bfrom\b|\bwhere\b|\binsert\b|\bupdate\b|\bdelete\b", re.IGNORECASE),
        re.compile(r"\bquery\b|\bbool\b|\bmust\b|\bmatch\b|\baggs\b", re.IGNORECASE),
        re.compile(r"[{}[\]\n\r]"),
    )

    def __init__(self, client: ChatCompletionClient | None = None, enabled: bool | None = None) -> None:
        self.client = client or OpenAICompatibleChatClient(timeout_seconds=12)
        if enabled is None:
            enabled = os.getenv("SUPPORT_DIAGNOSIS_QUERY_EXPANSION_ENABLED", "true").lower() not in {"0", "false", "no", "off"}
        self.enabled = enabled

    @property
    def configured(self) -> bool:
        return self.enabled and bool(getattr(self.client, "configured", True))

    def should_expand(self, case: InvestigationCase) -> bool:
        if not self.configured:
            return False
        text = (case.user_input or "").lower()
        error_type = str(case.entities.get("error_type") or "").lower()
        has_timeout = any(term in text or term in error_type for term in ("超时", "timeout", "timed out"))
        if not has_timeout:
            return False
        return not (case.entities.get("external_service") and case.entities.get("problem_family") and case.entities.get("api_name"))

    async def expand_case(self, case: InvestigationCase) -> InvestigationCase:
        if not self.should_expand(case):
            return case
        payload = self._compact_case(case)
        messages = [
            {
                "role": "system",
                "content": (
                    "你是受控的诊断检索词扩展器。只输出 JSON 对象，不要 Markdown。"
                    "允许字段仅为 keywords, service_aliases, external_services, problem_families, api_names。"
                    "每个字段值必须是字符串数组，最多 8 项。"
                    "禁止输出 SQL、Elasticsearch DSL、查询语法、根因判断或自然语言解释。"
                    "problem_families 只能包含 external_api_timeout。"
                ),
            },
            {
                "role": "user",
                "content": json.dumps(payload, ensure_ascii=False, default=str)[:4000],
            },
        ]
        raw = await self.client.complete(messages)
        expansion = self._parse_response(raw)
        if not expansion:
            return case
        return self._apply_expansion(case, expansion)

    def _compact_case(self, case: InvestigationCase) -> dict[str, Any]:
        return sanitize_dict({
            "user_input": sanitize_text(case.user_input)[:1000],
            "entities": case.entities,
            "clues": {
                "time_window": case.clues.time_window.raw if case.clues else "",
                "service_candidates": [item.value for item in case.clues.service_candidates] if case.clues else [],
                "api_names": [item.value for item in case.clues.api_names] if case.clues else [],
                "error_keywords": [item.value for item in case.clues.error_keywords] if case.clues else [],
                "external_services": [item.value for item in case.clues.external_services] if case.clues else [],
                "problem_families": [item.value for item in case.clues.problem_families] if case.clues else [],
            },
        })

    def _parse_response(self, raw: str) -> dict[str, list[str]]:
        text = sanitize_text(raw).strip()
        if not text:
            return {}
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
        if not isinstance(data, dict):
            return {}
        expansion: dict[str, list[str]] = {}
        for key, value in data.items():
            if key not in self.ALLOWED_KEYS or not isinstance(value, list):
                continue
            cleaned = [item for item in (self._clean_value(entry) for entry in value) if item]
            if key == "problem_families":
                cleaned = [item for item in cleaned if item in self.ALLOWED_PROBLEM_FAMILIES]
            if cleaned:
                expansion[key] = list(dict.fromkeys(cleaned))[:self.MAX_ITEMS_PER_KEY]
        return expansion

    def _clean_value(self, value: Any) -> str:
        if not isinstance(value, str):
            return ""
        cleaned = sanitize_text(value).strip().strip("`'\"")
        if not cleaned or len(cleaned) > self.MAX_VALUE_LENGTH:
            return ""
        if any(pattern.search(cleaned) for pattern in self.REJECT_PATTERNS):
            return ""
        return cleaned

    def _apply_expansion(self, case: InvestigationCase, expansion: dict[str, list[str]]) -> InvestigationCase:
        if case.clues is None:
            return case
        self._extend_clues(case.clues.error_keywords, expansion.get("keywords", []), "llm structured query expansion")
        self._extend_clues(case.clues.service_candidates, expansion.get("service_aliases", []), "llm service alias expansion")
        self._extend_clues(case.clues.external_services, expansion.get("external_services", []), "llm external service expansion")
        self._extend_clues(case.clues.problem_families, expansion.get("problem_families", []), "llm problem-family expansion")
        self._extend_clues(case.clues.api_names, expansion.get("api_names", []), "llm API-name expansion")
        raw_terms = [
            *expansion.get("keywords", []),
            *expansion.get("service_aliases", []),
            *expansion.get("external_services", []),
            *expansion.get("api_names", []),
        ]
        self._extend_clues(case.clues.raw_terms, raw_terms, "llm raw search-term expansion")

        if not case.entities.get("external_service") and expansion.get("external_services"):
            case.entities["external_service"] = expansion["external_services"][0]
        if not case.entities.get("problem_family") and expansion.get("problem_families"):
            case.entities["problem_family"] = expansion["problem_families"][0]
        if not case.entities.get("api_name") and expansion.get("api_names"):
            case.entities["api_name"] = expansion["api_names"][0]
        return case

    def _extend_clues(self, target: list[ClueValue], values: list[str], reason: str) -> None:
        existing = {item.value.lower() for item in target}
        for value in values:
            if value.lower() in existing:
                continue
            target.append(ClueValue(value=value, source="llm", confidence="medium", reason=reason))
            existing.add(value.lower())
