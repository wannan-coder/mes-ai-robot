from __future__ import annotations

from models.support_diagnosis_models import DiagnosisResponse, SupportDiagnosisRequest
from services.diagnosis_runtime import DiagnosisRuntime


class SupportDiagnosisAgent:
    def __init__(self, runtime: DiagnosisRuntime | None = None) -> None:
        self.runtime = runtime or DiagnosisRuntime()

    async def diagnose(self, request: SupportDiagnosisRequest) -> DiagnosisResponse:
        return await self.runtime.run(request)

    def render_markdown(self, response: DiagnosisResponse) -> str:
        lines = [
            "# 技术支持诊断结果",
            "",
            f"- **Case ID**: `{response.case_id}`",
            f"- **置信度**: `{response.confidence}`",
            f"- **阶段**: `{response.stage}`",
            "",
            "## 诊断摘要",
            response.summary or "暂无摘要",
            "",
            "## 关键证据",
        ]
        if response.evidence:
            for item in response.evidence:
                lines.append(f"- [{item.type}] {item.source}: {item.summary}")
        else:
            lines.append("- 暂无证据")
        lines.extend(["", "## 缺失线索"])
        lines.extend([f"- {slot}" for slot in response.missing_slots] or ["- 无"])
        lines.extend(["", "## 下一步建议"])
        lines.extend([f"{idx}. {action}" for idx, action in enumerate(response.next_actions, 1)] or ["1. 暂无"])
        return "\n".join(lines)
