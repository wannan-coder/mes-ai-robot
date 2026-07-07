from __future__ import annotations

import json
import os
import re
from typing import Any, Protocol

import httpx

from models.support_diagnosis_models import InvestigationCase
from services.evidence_bundle import EvidenceBundle, EvidenceBundleBuilder
from services.prompts.final_summary_prompt import FINAL_SUMMARY_PROMPT
from tools.sanitizer import sanitize_dict, sanitize_text


class ChatCompletionClient(Protocol):
    async def complete(self, messages: list[dict[str, str]]) -> str:
        ...


class OpenAICompatibleChatClient:
    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout_seconds: float = 30,
    ) -> None:
        self.api_key = api_key if api_key is not None else os.getenv("OPENAI_API_KEY", "")
        self.base_url = (base_url if base_url is not None else os.getenv("OPENAI_BASE_URL", "")).rstrip("/")
        self.model = model if model is not None else os.getenv("MODEL_NAME", "")
        self.timeout_seconds = timeout_seconds

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self.base_url and self.model)

    async def complete(self, messages: list[dict[str, str]]) -> str:
        if not self.configured:
            raise RuntimeError("LLM is not configured")
        payload = {"model": self.model, "messages": messages, "temperature": 0.2}
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.post(f"{self.base_url}/chat/completions", json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()
        return str(data["choices"][0]["message"]["content"])


class EvidenceLlmSummarizer:
    def __init__(self, client: ChatCompletionClient | None = None) -> None:
        self.client = client or OpenAICompatibleChatClient()

    @property
    def configured(self) -> bool:
        return bool(getattr(self.client, "configured", True))

    async def summarize(self, case: InvestigationCase) -> str:
        return await self.summarize_bundle(EvidenceBundleBuilder().build(case))

    async def summarize_bundle(self, bundle: EvidenceBundle) -> str:
        payload = self._compact_bundle(bundle)
        messages = [
            {
                "role": "system",
                "content": FINAL_SUMMARY_PROMPT,
            },
            {
                "role": "user",
                "content": "EvidenceBundle:\n" + json.dumps(payload, ensure_ascii=False, default=str)[:12000],
            },
        ]
        return sanitize_text(await self.client.complete(messages))

    def _compact_bundle(self, bundle: EvidenceBundle) -> dict[str, Any]:
        return sanitize_dict({
            "current_case": bundle.current_case,
            "diagnosis_level": bundle.diagnosis_level,
            "evidence_grade_reasons": list(bundle.evidence_grade_reasons),
            "verified_types": [item.type for item in bundle.verified_evidence],
            "historical_count": len(bundle.historical_evidence),
            "gap_reason_codes": [item.content.get("reason_code") for item in bundle.gaps if item.content.get("reason_code")],
            "verified_evidence": [self._compact_evidence(item) for item in bundle.verified_evidence[:8]],
            "historical_evidence": [self._compact_evidence(item) for item in bundle.historical_evidence[:6]],
            "gaps": [self._compact_evidence(item) for item in bundle.gaps[:8]],
            "guardrails": bundle.guardrails,
        })

    def _compact_evidence(self, item: Any) -> dict[str, Any]:
        content = item.content or {}
        compact_content: dict[str, Any] = {}
        for key in (
            "reason_code",
            "template",
            "row_count",
            "case_id",
            "historical_only",
            "matched_reason",
            "root_cause_pattern",
            "keywords",
            "matched_keywords",
            "source_files",
            "attempts",
            "diagnostic_scope",
            "root_cause_confirmed",
            "interpretation_guardrail",
            "columns",
            "data",
        ):
            if key in content:
                compact_content[key] = content[key]
        if "data" in compact_content and isinstance(compact_content["data"], list):
            compact_content["data"] = compact_content["data"][:3]
        if "attempts" in compact_content and isinstance(compact_content["attempts"], list):
            compact_content["attempts"] = compact_content["attempts"][:8]
        if item.type == "historical_case":
            for key in ("root_cause_pattern",):
                if key in compact_content:
                    compact_content[key] = self._redact_historical_ids(str(compact_content[key]))
            if "matched_reason" in compact_content:
                compact_content["matched_reason"] = list(compact_content["matched_reason"])
        if "plan" in content and isinstance(content["plan"], dict):
            plan = content["plan"]
            compact_content["plan"] = {
                "mode": plan.get("mode"),
                "time_window": plan.get("time_window"),
                "trace_id": plan.get("trace_id"),
                "request_id": plan.get("request_id"),
                "service": plan.get("service"),
                "keywords": plan.get("keywords"),
            }
        if "hits" in content:
            compact_content["hit_count"] = len(content.get("hits") or [])
        if "modules" in content:
            compact_content["module_count"] = len(content.get("modules") or [])
        return {
            "type": item.type,
            "source": item.source,
            "summary": sanitize_text(item.summary),
            "supports": list(item.supports[:5]),
            "confidence": item.confidence,
            "content": sanitize_dict(compact_content),
        }

    def _redact_historical_ids(self, text: str) -> str:
        patterns = [
            r"patientId\s*[:=：]?\s*[A-Za-z0-9_.-]+",
            r"patient_id\s*[:=：]?\s*[A-Za-z0-9_.-]+",
            r"orderId\s*[:=：]?\s*[A-Za-z0-9_.-]+",
            r"order_id\s*[:=：]?\s*[A-Za-z0-9_.-]+",
            r"traceId\s*[:=：]?\s*[A-Za-z0-9_.-]+",
            r"trace_id\s*[:=：]?\s*[A-Za-z0-9_.-]+",
            r"requestId\s*[:=：]?\s*[A-Za-z0-9_.-]+",
            r"request_id\s*[:=：]?\s*[A-Za-z0-9_.-]+",
        ]
        redacted = text
        for pattern in patterns:
            redacted = re.sub(pattern, "[历史业务ID已脱敏]", redacted, flags=re.IGNORECASE)
        return redacted
