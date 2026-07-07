from __future__ import annotations

from models.support_diagnosis_models import Evidence, InvestigationCase
from tools.graphify_tool import GraphifyTool, create_graphify_tool


class GraphRAGLocator:
    TIMEOUT_TERMS = ("timeout", "timed out", "Read timed out", "SocketTimeoutException", "超时")
    EXTERNAL_SERVICE_TERMS = {
        "顺丰": ("顺丰", "shunfeng", "SFExpress", "SF"),
    }
    LOW_VALUE_PATH_MARKERS = ("report_templates.py", "docs/", "/docs/", "\\docs\\")

    def __init__(self, graphify_tool: GraphifyTool | None = None) -> None:
        self.graphify_tool = graphify_tool or create_graphify_tool()

    async def locate(self, case: InvestigationCase) -> list[Evidence]:
        keywords = self._keywords(case)
        if not keywords:
            return [Evidence(type="gap", source="GraphRAG", summary="No graph query keywords extracted", content={"reason_code": "graph_no_keywords"}, confidence=0.0)]
        try:
            modules = await self.graphify_tool.find_related_modules(keywords)
        except FileNotFoundError as exc:
            return [Evidence(type="gap", source="Graphify", summary="Graphify graph not configured", content={"reason_code": "graph_unavailable", "error": str(exc)}, confidence=0.0)]
        except Exception as exc:
            return [Evidence(type="gap", source="Graphify", summary="Graphify query failed", content={"reason_code": "graph_query_failed", "error": str(exc)}, confidence=0.0)]

        if not modules:
            return [Evidence(type="gap", source="Graphify", summary="No graph candidates found", content={"reason_code": "graph_no_candidates", "keywords": keywords}, confidence=0.0)]

        filtered_modules = [item for item in modules if not self._is_low_value_candidate(item)]
        selected_modules = filtered_modules or modules
        reason_code = "graph_candidates_found" if filtered_modules else "graph_low_value_candidate"
        confidence = 0.7 if filtered_modules else 0.3
        source_files = []
        neighbors = []
        matched_keywords = []
        for item in selected_modules[:20]:
            source_files.extend(item.get("source_files") or [item.get("source_file", "")])
            neighbors.extend(item.get("neighbors", [])[:5])
            if item.get("keyword_matched"):
                matched_keywords.append(item["keyword_matched"])

        return [Evidence(
            type="graph",
            source="Graphify",
            summary=f"Graphify located {len(selected_modules)} candidate modules" if filtered_modules else "Graphify only found low-value template candidates",
            content={
                "reason_code": reason_code,
                "candidate_only": True,
                "keywords": keywords,
                "modules": selected_modules[:20],
                "neighbors": neighbors[:30],
                "source_files": [value for value in dict.fromkeys(source_files) if value][:20],
                "matched_keywords": list(dict.fromkeys(matched_keywords)),
                "filtered_low_value_count": len(modules) - len(filtered_modules),
            },
            supports=[str(item.get("label", "")) for item in selected_modules[:10] if isinstance(item, dict)],
            confidence=confidence,
        )]

    def _keywords(self, case: InvestigationCase) -> list[str]:
        values = []
        for key in ("api_name", "api_names", "external_service", "service", "field", "api_path", "error_type", "keywords", "table", "register_no", "order_id"):
            value = case.entities.get(key, "")
            if value:
                values.extend([part.strip() for part in value.split(",") if part.strip()])
        if case.clues:
            values.extend(item.value for item in case.clues.api_names)
            values.extend(item.value for item in case.clues.external_services)
            values.extend(item.value for item in case.clues.service_candidates)
        for external_service in [str(case.entities.get("external_service") or "")]:
            values.extend(self.EXTERNAL_SERVICE_TERMS.get(external_service, ()))
        if case.entities.get("problem_family") == "external_api_timeout":
            values.extend(self.TIMEOUT_TERMS)
        values.extend([slot for slot in ("addVisitBraceOrder", "saveVisitBraceOrder") if "重启订单" in case.user_input])
        return list(dict.fromkeys(values))[:8]

    def _is_low_value_candidate(self, item: dict) -> bool:
        source_file = str(item.get("source_file") or "").replace("\\", "/")
        return any(marker.replace("\\", "/") in source_file for marker in self.LOW_VALUE_PATH_MARKERS)
