from __future__ import annotations

import os
from pathlib import Path

from tools.graphify_client import GraphifyClient


DEFAULT_REQUIRED_LABELS = [
    "DiagnosisRuntimeGraph",
    "KnowledgeStore",
    "MCPToolRegistry",
    "GraphifyClient",
    "SupportDiagnosisAgent",
]


class GraphifyTool:
    """Graphify graph navigation tool for diagnosis evidence."""

    def __init__(self, graph_path: str | None = None):
        self.graph_path = graph_path or os.getenv("GRAPHIFY_GRAPH_PATH") or self._default_graph_path()
        self._client: GraphifyClient | None = None

    def _default_graph_path(self) -> str:
        tool_file = Path(__file__).resolve()
        candidates = [
            tool_file.parents[2] / "graphify-out" / "graph.json",
            tool_file.parents[3] / "graphify-out" / "graph.json",
            tool_file.parents[1] / "graphify-out" / "graph.json",
            Path.cwd() / "graphify-out" / "graph.json",
        ]
        for candidate in candidates:
            if candidate.exists():
                return str(candidate)
        return str(candidates[0])

    def _get_client(self) -> GraphifyClient:
        if self._client is None:
            self._client = GraphifyClient(self.graph_path)
        return self._client

    async def find_related_modules(self, keywords: list[str]) -> list[dict]:
        client = self._get_client()
        results = []
        for keyword in keywords:
            nodes = client.find_nodes_by_keyword(keyword, limit=20)
            for node in nodes:
                context = client.get_one_hop_context(node.id, max_neighbors=8)
                neighbors = context.get("neighbors", []) if isinstance(context, dict) else []
                results.append({
                    "id": node.id,
                    "label": node.label,
                    "source_file": node.source_file,
                    "file_type": node.file_type,
                    "community": node.community,
                    "keyword_matched": keyword,
                    "neighbors": neighbors,
                    "source_files": list(dict.fromkeys([node.source_file] + [n.get("source_file", "") for n in neighbors if n.get("source_file")]))[:10],
                })
        seen = set()
        unique_results = []
        for item in results:
            if item["id"] not in seen:
                seen.add(item["id"])
                unique_results.append(item)
        return unique_results[:50]

    async def trace_data_flow(self, source_keyword: str, target_keyword: str) -> list[dict]:
        client = self._get_client()
        paths = client.trace_data_flow(source_keyword, target_keyword)
        return [
            {
                "start_node": path.start_node,
                "end_node": path.end_node,
                "nodes": [{"id": node.id, "label": node.label, "source_file": node.source_file} for node in path.nodes],
                "edges": [{"source": edge.source, "target": edge.target, "relation": edge.relation} for edge in path.edges],
                "length": path.length,
            }
            for path in paths
        ]

    async def find_api_handlers(self, api_pattern: str) -> list[dict]:
        return self._get_client().find_api_endpoints(api_pattern)

    async def get_module_context(self, node_id: str) -> dict:
        context = self._get_client().get_node_context(node_id)
        if "error" in context:
            return context
        return {
            "node": {"id": context["node"].id, "label": context["node"].label, "source_file": context["node"].source_file},
            "incoming_edges": [{"source": edge.source, "relation": edge.relation} for edge in context["incoming_edges"]],
            "outgoing_edges": [{"target": edge.target, "relation": edge.relation} for edge in context["outgoing_edges"]],
            "degree": context["degree"],
            "in_degree": context["in_degree"],
            "out_degree": context["out_degree"],
        }

    async def query_bfs(self, keyword: str, depth: int = 3) -> dict:
        result = self._get_client().query_bfs(keyword, depth)
        if "error" in result:
            return result
        return {
            "start_keyword": result["start_keyword"],
            "depth": result["depth"],
            "nodes": [{"id": node.id, "label": node.label, "source_file": node.source_file} for node in result["nodes"]],
            "edges": [{"source": edge.source, "target": edge.target, "relation": edge.relation} for edge in result["edges"]],
            "total_nodes": result["total_nodes"],
            "total_edges": result["total_edges"],
        }

    def get_stats(self) -> dict:
        return self._get_client().get_stats()

    def check_required_nodes(self, required_labels: list[str] | None = None) -> dict:
        labels = required_labels or DEFAULT_REQUIRED_LABELS
        graph_path = Path(self.graph_path)
        if not graph_path.exists():
            return {
                "status": "missing",
                "graph_exists": False,
                "graph_path_configured": bool(self.graph_path),
                "required_nodes": {label: False for label in labels},
            }
        try:
            stats = self.get_stats()
            required_nodes = self._get_client().find_node_labels(labels)
        except Exception as exc:
            return {
                "status": "error",
                "graph_exists": graph_path.exists(),
                "graph_path_configured": bool(self.graph_path),
                "required_nodes": {label: False for label in labels},
                "error": str(exc),
            }
        missing = [label for label, present in required_nodes.items() if not present]
        return {
            "status": "ok" if not missing else "stale",
            "graph_exists": True,
            "graph_path_configured": bool(self.graph_path),
            "required_nodes": required_nodes,
            "missing_nodes": missing,
            "stats": stats,
        }


def create_graphify_tool(graph_path: str | None = None) -> GraphifyTool:
    return GraphifyTool(graph_path)
