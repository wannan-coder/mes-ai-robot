from __future__ import annotations

from models.troubleshooting_models import TroubleshootingReport


class TriageReportRenderer:
    """Renders the phase-1 troubleshooting result as a stable Markdown report."""

    def render(self, report: TroubleshootingReport) -> str:
        lines = [
            "# Online Issue Troubleshooting Report",
            "",
            "## 1. Symptom",
            f"- Time window: {report.time_window or 'missing'}",
            f"- Business identifiers: {self._format_mapping(report.business_ids) or 'missing'}",
            f"- Symptom: {report.symptom or 'missing'}",
            "",
            "## 2. Investigation Scope",
            f"- Services / modules: {', '.join(report.service_scope) if report.service_scope else 'not located'}",
            "",
            "## 3. Key Evidence",
            "- Log evidence: phase 1 does not connect to the log platform yet.",
            "- SQL evidence: phase 1 does not execute SQL yet.",
            "- Code evidence:",
        ]

        if report.code_entries:
            for entry in report.code_entries:
                lines.append(
                    f"  - {entry.path}:{entry.line} | {entry.preview}"
                )
        else:
            lines.append("  - No matching code entry found in configured search roots.")

        lines.extend(
            [
                "",
                "## 4. Preliminary Conclusion",
                f"- {report.conclusion}",
                "",
                "## 5. Evidence Gaps",
            ]
        )

        if report.evidence_gaps:
            lines.extend(f"- {gap}" for gap in report.evidence_gaps)
        else:
            lines.append("- No phase-1 evidence gap recorded.")

        lines.extend(
            [
                "",
                "## 6. Next Steps",
            ]
        )
        lines.extend(f"- {step}" for step in report.next_steps)
        return "\n".join(lines)

    @staticmethod
    def _format_mapping(values: dict[str, str]) -> str:
        return ", ".join(f"{key}={value}" for key, value in values.items())

