from __future__ import annotations

from models.support_diagnosis_models import Evidence, InvestigationCase
from tools.graphify_tool import GraphifyTool, create_graphify_tool


class GraphRAGLocator:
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

        source_files = []
        neighbors = []
        matched_keywords = []
        for item in modules[:20]:
            source_files.extend(item.get("source_files") or [item.get("source_file", "")])
            neighbors.extend(item.get("neighbors", [])[:5])
            if item.get("keyword_matched"):
                matched_keywords.append(item["keyword_matched"])

        return [Evidence(
            type="graph",
            source="Graphify",
            summary=f"Graphify located {len(modules)} candidate modules",
            content={
                "reason_code": "graph_candidates_found",
                "candidate_only": True,
                "keywords": keywords,
                "modules": modules[:20],
                "neighbors": neighbors[:30],
                "source_files": [value for value in dict.fromkeys(source_files) if value][:20],
                "matched_keywords": list(dict.fromkeys(matched_keywords)),
            },
            supports=[str(item.get("label", "")) for item in modules[:10] if isinstance(item, dict)],
            confidence=0.7,
        )]

    def _keywords(self, case: InvestigationCase) -> list[str]:
        values = []
        for key in ("field", "api_path", "error_type", "keywords", "table"):
            value = case.entities.get(key, "")
            if value:
                values.extend([part.strip() for part in value.split(",") if part.strip()])
        values.extend([slot for slot in ("addVisitBraceOrder", "saveVisitBraceOrder") if "重启订单" in case.user_input])
        return list(dict.fromkeys(values))[:8]
