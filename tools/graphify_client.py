from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import networkx as nx
from networkx.readwrite import json_graph


@dataclass
class GraphNode:
    id: str
    label: str
    file_type: str
    source_file: str
    source_location: str | None
    community: int | None
    incoming_edges: list["GraphEdge"] = field(default_factory=list)
    outgoing_edges: list["GraphEdge"] = field(default_factory=list)


@dataclass
class GraphEdge:
    source: str
    target: str
    relation: str
    confidence: str
    confidence_score: float
    source_file: str | None = None


@dataclass
class GraphPath:
    start_node: str
    end_node: str
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    length: int


class GraphifyClient:
    """Graphify graph.json query client with lightweight in-memory indexes."""

    def __init__(self, graph_path: str):
        self.graph_path = Path(graph_path)
        self._graph: nx.Graph | nx.DiGraph | None = None
        self._nodes_cache: dict[str, GraphNode] = {}
        self._raw_data: dict | None = None
        self._label_index: dict[str, set[str]] = defaultdict(set)
        self._source_file_index: dict[str, set[str]] = defaultdict(set)
        self._community_index: dict[int, set[str]] = defaultdict(set)

    def _load_graph(self) -> nx.Graph | nx.DiGraph:
        if self._graph is not None:
            return self._graph
        if not self.graph_path.exists():
            raise FileNotFoundError(f"Graph file not found: {self.graph_path}")
        self._raw_data = json.loads(self.graph_path.read_text(encoding="utf-8"))
        self._graph = json_graph.node_link_graph(self._raw_data, edges="links")
        self._build_indexes()
        return self._graph

    def _build_indexes(self) -> None:
        if self._graph is None:
            return
        for node_id, node_data in self._graph.nodes(data=True):
            node = GraphNode(
                id=str(node_id),
                label=node_data.get("label", str(node_id)),
                file_type=node_data.get("file_type", "unknown"),
                source_file=node_data.get("source_file", ""),
                source_location=node_data.get("source_location"),
                community=node_data.get("community"),
            )
            self._nodes_cache[str(node_id)] = node
            for token in self._tokens(node.label):
                self._label_index[token].add(str(node_id))
            for token in self._tokens(node.source_file):
                self._source_file_index[token].add(str(node_id))
            if node.community is not None:
                self._community_index[int(node.community)].add(str(node_id))

    @property
    def graph(self) -> nx.Graph | nx.DiGraph:
        return self._load_graph()

    def get_stats(self) -> dict:
        graph = self._load_graph()
        return {
            "nodes": graph.number_of_nodes(),
            "edges": graph.number_of_edges(),
            "communities": len(set(d.get("community", -1) for _, d in graph.nodes(data=True))),
        }


    def has_node_label(self, label: str) -> bool:
        self._load_graph()
        label_lower = label.lower()
        return any(node.label.lower() == label_lower for node in self._nodes_cache.values())

    def find_node_labels(self, labels: list[str]) -> dict[str, bool]:
        return {label: self.has_node_label(label) for label in labels}
    def find_nodes_by_keyword(self, keyword: str, file_type: str | None = None, limit: int = 50) -> list[GraphNode]:
        graph = self._load_graph()
        keyword_lower = keyword.lower()
        candidate_ids: set[str] = set()
        for token in self._tokens(keyword):
            candidate_ids.update(self._label_index.get(token, set()))
            candidate_ids.update(self._source_file_index.get(token, set()))
        if not candidate_ids:
            for node_id, node_data in graph.nodes(data=True):
                if keyword_lower in str(node_data.get("label", "")).lower():
                    candidate_ids.add(str(node_id))
        results: list[GraphNode] = []
        for node_id in candidate_ids:
            node = self._nodes_cache.get(node_id)
            if not node:
                continue
            if file_type and node.file_type != file_type:
                continue
            results.append(node)
            if len(results) >= limit:
                break
        return results

    def find_nodes_by_file(self, file_pattern: str, limit: int = 100) -> list[GraphNode]:
        graph = self._load_graph()
        pattern_lower = file_pattern.lower()
        candidate_ids: set[str] = set()
        for token in self._tokens(file_pattern):
            candidate_ids.update(self._source_file_index.get(token, set()))
        if not candidate_ids:
            for node_id, node_data in graph.nodes(data=True):
                if pattern_lower in str(node_data.get("source_file", "")).lower():
                    candidate_ids.add(str(node_id))
        return [self._nodes_cache[node_id] for node_id in list(candidate_ids)[:limit] if node_id in self._nodes_cache]

    def get_one_hop_context(self, node_id: str, max_neighbors: int = 20) -> dict[str, Any]:
        context = self.get_node_context(node_id)
        if "error" in context:
            return context
        neighbors = []
        for edge in context["incoming_edges"][:max_neighbors]:
            node = self._nodes_cache.get(edge.source)
            neighbors.append({
                "direction": "incoming",
                "node_id": edge.source,
                "label": node.label if node else edge.source,
                "source_file": node.source_file if node else edge.source_file,
                "relation": edge.relation,
            })
        remain = max_neighbors - len(neighbors)
        for edge in context["outgoing_edges"][:remain]:
            node = self._nodes_cache.get(edge.target)
            neighbors.append({
                "direction": "outgoing",
                "node_id": edge.target,
                "label": node.label if node else edge.target,
                "source_file": node.source_file if node else edge.source_file,
                "relation": edge.relation,
            })
        return {"node": context["node"], "neighbors": neighbors, "degree": context["degree"]}

    def get_node_context(self, node_id: str) -> dict:
        graph = self._load_graph()
        node_key = str(node_id)
        if node_key not in self._nodes_cache:
            matched = self.find_nodes_by_keyword(node_key.split("_")[-1], limit=1)
            if not matched:
                return {"error": f"Node not found: {node_id}"}
            node_key = matched[0].id
        node = self._nodes_cache[node_key]
        if graph.is_directed():
            incoming = [self._edge(pred, node_key, graph.edges[pred, node_key]) for pred in graph.predecessors(node_key)]
            outgoing = [self._edge(node_key, succ, graph.edges[node_key, succ]) for succ in graph.successors(node_key)]
            in_degree = graph.in_degree(node_key)
            out_degree = graph.out_degree(node_key)
        else:
            incoming = []
            outgoing = [self._edge(node_key, neighbor, graph.edges[node_key, neighbor]) for neighbor in graph.neighbors(node_key)]
            in_degree = graph.degree(node_key)
            out_degree = graph.degree(node_key)
        return {
            "node": node,
            "incoming_edges": incoming,
            "outgoing_edges": outgoing,
            "degree": graph.degree(node_key),
            "in_degree": in_degree,
            "out_degree": out_degree,
        }

    def find_shortest_path(self, source_keyword: str, target_keyword: str) -> GraphPath | None:
        graph = self._load_graph()
        source_nodes = self.find_nodes_by_keyword(source_keyword, limit=3)
        target_nodes = self.find_nodes_by_keyword(target_keyword, limit=3)
        best_path = None
        best_length = float("inf")
        for src in source_nodes:
            for tgt in target_nodes:
                try:
                    path = nx.shortest_path(graph, src.id, tgt.id)
                except (nx.NetworkXNoPath, nx.NodeNotFound):
                    continue
                if len(path) < best_length:
                    best_length = len(path)
                    best_path = path
        if not best_path:
            return None
        return self._path_from_ids(best_path)

    def find_api_endpoints(self, api_pattern: str) -> list[dict]:
        graph = self._load_graph()
        results = []
        for _, node_data in graph.nodes(data=True):
            source_file = str(node_data.get("source_file", ""))
            label = str(node_data.get("label", ""))
            if "Controller" in source_file and api_pattern.lower() in source_file.lower():
                results.append({
                    "method": label.lstrip(".").replace("()", ""),
                    "file": source_file,
                    "location": node_data.get("source_location"),
                    "community": node_data.get("community"),
                })
        return results

    def get_community_members(self, community_id: int) -> list[GraphNode]:
        self._load_graph()
        return [self._nodes_cache[node_id] for node_id in self._community_index.get(community_id, set()) if node_id in self._nodes_cache]

    def trace_data_flow(self, start_keyword: str, end_keyword: str, max_depth: int = 10) -> list[GraphPath]:
        graph = self._load_graph()
        start_nodes = self.find_nodes_by_keyword(start_keyword, limit=3)
        end_nodes = self.find_nodes_by_keyword(end_keyword, limit=3)
        paths: list[GraphPath] = []
        for src in start_nodes:
            for tgt in end_nodes:
                try:
                    for path in nx.all_simple_paths(graph, src.id, tgt.id, cutoff=max_depth):
                        paths.append(self._path_from_ids(path))
                except (nx.NetworkXNoPath, nx.NodeNotFound):
                    continue
        paths.sort(key=lambda item: item.length)
        return paths[:10]

    def query_bfs(self, keyword: str, depth: int = 3) -> dict:
        graph = self._load_graph()
        start_nodes = self.find_nodes_by_keyword(keyword, limit=3)
        if not start_nodes:
            return {"error": f"No nodes found for keyword: {keyword}"}
        visited = set()
        all_nodes = []
        all_edges = []
        frontier = [node.id for node in start_nodes]
        for _ in range(depth):
            next_frontier = set()
            for node_id in frontier:
                if node_id in visited:
                    continue
                visited.add(node_id)
                node = self._nodes_cache.get(node_id)
                if node:
                    all_nodes.append(node)
                for neighbor in graph.neighbors(node_id):
                    if neighbor not in visited:
                        next_frontier.add(neighbor)
                        all_edges.append(self._edge(node_id, neighbor, graph.edges[node_id, neighbor]))
            frontier = list(next_frontier)
        return {"start_keyword": keyword, "depth": depth, "nodes": all_nodes, "edges": all_edges, "total_nodes": len(all_nodes), "total_edges": len(all_edges)}

    def _path_from_ids(self, node_ids: list[str]) -> GraphPath:
        graph = self._load_graph()
        edges = [self._edge(node_ids[i], node_ids[i + 1], graph.edges[node_ids[i], node_ids[i + 1]]) for i in range(len(node_ids) - 1)]
        return GraphPath(
            start_node=node_ids[0],
            end_node=node_ids[-1],
            nodes=[self._nodes_cache[node_id] for node_id in node_ids if node_id in self._nodes_cache],
            edges=edges,
            length=len(node_ids) - 1,
        )

    def _edge(self, source: str, target: str, data: dict[str, Any]) -> GraphEdge:
        return GraphEdge(
            source=source,
            target=target,
            relation=data.get("relation", ""),
            confidence=data.get("confidence", "UNKNOWN"),
            confidence_score=data.get("confidence_score", 0.5),
            source_file=data.get("source_file"),
        )

    def _tokens(self, text: str) -> list[str]:
        tokens = re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]+", str(text).lower())
        expanded: list[str] = []
        for token in tokens:
            expanded.append(token)
            expanded.extend(part for part in re.split(r"[_./:-]+", token) if part)
        return list(dict.fromkeys(expanded))


def load_graphify_client(graph_path: str) -> GraphifyClient:
    return GraphifyClient(graph_path)
