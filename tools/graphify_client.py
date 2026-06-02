"""
Graphify 知识图谱查询客户端

连接已有的 Graphify 知识图谱，支持：
- 节点查询（按关键词、标签）
- 边查询（关系追踪）
- 路径分析（最短路径）
- 社区发现（相关模块）
"""

from __future__ import annotations

import json
import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
import networkx as nx
from networkx.readwrite import json_graph


@dataclass
class GraphNode:
    """图谱节点"""
    id: str
    label: str
    file_type: str
    source_file: str
    source_location: str | None
    community: int | None

    # 连接信息
    incoming_edges: list[GraphEdge] = field(default_factory=list)
    outgoing_edges: list[GraphEdge] = field(default_factory=list)


@dataclass
class GraphEdge:
    """图谱边"""
    source: str
    target: str
    relation: str
    confidence: str
    confidence_score: float
    source_file: str | None = None


@dataclass
class GraphPath:
    """路径分析结果"""
    start_node: str
    end_node: str
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    length: int


class GraphifyClient:
    """Graphify 知识图谱查询客户端"""

    def __init__(self, graph_path: str):
        """
        初始化 Graphify 客户端。

        Args:
            graph_path: graph.json 文件路径
                例如: D:/gitlab/mes-ai-coding/code/ls-wb/graphify-out/graph.json
        """
        self.graph_path = Path(graph_path)
        self._graph: nx.DiGraph | None = None
        self._nodes_cache: dict[str, GraphNode] = {}
        self._raw_data: dict | None = None

    def _load_graph(self) -> nx.DiGraph:
        """加载图谱数据"""
        if self._graph is not None:
            return self._graph

        if not self.graph_path.exists():
            raise FileNotFoundError(f"Graph file not found: {self.graph_path}")

        self._raw_data = json.loads(self.graph_path.read_text(encoding="utf-8"))
        self._graph = json_graph.node_link_graph(self._raw_data, edges="links")

        # 构建节点缓存
        for node_id, node_data in self._graph.nodes(data=True):
            self._nodes_cache[node_id] = GraphNode(
                id=node_id,
                label=node_data.get("label", node_id),
                file_type=node_data.get("file_type", "unknown"),
                source_file=node_data.get("source_file", ""),
                source_location=node_data.get("source_location"),
                community=node_data.get("community"),
            )

        return self._graph

    @property
    def graph(self) -> nx.DiGraph:
        """获取图谱对象"""
        return self._load_graph()

    def get_stats(self) -> dict:
        """获取图谱统计信息"""
        G = self._load_graph()
        return {
            "nodes": G.number_of_nodes(),
            "edges": G.number_of_edges(),
            "communities": len(set(
                d.get("community", -1) for _, d in G.nodes(data=True)
            )),
        }

    def find_nodes_by_keyword(
        self,
        keyword: str,
        file_type: str | None = None,
        limit: int = 50,
    ) -> list[GraphNode]:
        """
        按关键词查找节点。

        Args:
            keyword: 搜索关键词（不区分大小写）
            file_type: 可选的文件类型过滤 (code, document, paper, image)
            limit: 返回结果数量限制

        Returns:
            匹配的节点列表

        Example:
            >>> client.find_nodes_by_keyword("diaphragm")
            [GraphNode(id='...', label='DiaphragmDto', ...), ...]
        """
        G = self._load_graph()
        keyword_lower = keyword.lower()
        results = []

        for node_id, node_data in G.nodes(data=True):
            label = node_data.get("label", "")
            if keyword_lower in label.lower():
                if file_type and node_data.get("file_type") != file_type:
                    continue
                results.append(self._nodes_cache.get(node_id) or GraphNode(
                    id=node_id,
                    label=label,
                    file_type=node_data.get("file_type", "unknown"),
                    source_file=node_data.get("source_file", ""),
                    source_location=node_data.get("source_location"),
                    community=node_data.get("community"),
                ))
                if len(results) >= limit:
                    break

        return results

    def find_nodes_by_file(
        self,
        file_pattern: str,
        limit: int = 100,
    ) -> list[GraphNode]:
        """
        按文件路径模式查找节点。

        Args:
            file_pattern: 文件路径模式（支持部分匹配）
            limit: 返回结果数量限制

        Returns:
            匹配的节点列表

        Example:
            >>> client.find_nodes_by_file("PrintLabelsServiceImpl")
            [GraphNode(id='...', label='getInnerLabels', ...), ...]
        """
        G = self._load_graph()
        results = []

        for node_id, node_data in G.nodes(data=True):
            source_file = node_data.get("source_file", "")
            if file_pattern.lower() in source_file.lower():
                results.append(self._nodes_cache.get(node_id) or GraphNode(
                    id=node_id,
                    label=node_data.get("label", ""),
                    file_type=node_data.get("file_type", "unknown"),
                    source_file=source_file,
                    source_location=node_data.get("source_location"),
                    community=node_data.get("community"),
                ))
                if len(results) >= limit:
                    break

        return results

    def get_node_context(self, node_id: str) -> dict:
        """
        获取节点的完整上下文。

        Args:
            node_id: 节点 ID

        Returns:
            包含节点、入边、出边、相关节点的字典
        """
        G = self._load_graph()

        if node_id not in self._nodes_cache:
            # 尝试模糊匹配
            matched = self.find_nodes_by_keyword(node_id.split("_")[-1], limit=1)
            if matched:
                node_id = matched[0].id
            else:
                return {"error": f"Node not found: {node_id}"}

        node = self._nodes_cache.get(node_id)
        if not node:
            return {"error": f"Node not found: {node_id}"}

        # 获取入边（调用者）
        incoming = []
        for pred in G.predecessors(node_id):
            edge_data = G.edges[pred, node_id]
            incoming.append(GraphEdge(
                source=pred,
                target=node_id,
                relation=edge_data.get("relation", ""),
                confidence=edge_data.get("confidence", "UNKNOWN"),
                confidence_score=edge_data.get("confidence_score", 0.5),
                source_file=edge_data.get("source_file"),
            ))

        # 获取出边（被调用）
        outgoing = []
        for succ in G.successors(node_id):
            edge_data = G.edges[node_id, succ]
            outgoing.append(GraphEdge(
                source=node_id,
                target=succ,
                relation=edge_data.get("relation", ""),
                confidence=edge_data.get("confidence", "UNKNOWN"),
                confidence_score=edge_data.get("confidence_score", 0.5),
                source_file=edge_data.get("source_file"),
            ))

        return {
            "node": node,
            "incoming_edges": incoming,
            "outgoing_edges": outgoing,
            "degree": G.degree(node_id),
            "in_degree": G.in_degree(node_id),
            "out_degree": G.out_degree(node_id),
        }

    def find_shortest_path(
        self,
        source_keyword: str,
        target_keyword: str,
    ) -> GraphPath | None:
        """
        查找两个节点间的最短路径。

        Args:
            source_keyword: 起始节点关键词
            target_keyword: 目标节点关键词

        Returns:
            路径对象，如果不存在路径则返回 None

        Example:
            >>> client.find_shortest_path("getInnerLabels", "diaphragm_code")
            GraphPath(start_node='...', end_node='...', nodes=[...], ...)
        """
        G = self._load_graph()

        # 查找起始和目标节点
        source_nodes = self.find_nodes_by_keyword(source_keyword, limit=3)
        target_nodes = self.find_nodes_by_keyword(target_keyword, limit=3)

        if not source_nodes or not target_nodes:
            return None

        # 尝试找到最短路径
        best_path = None
        best_length = float('inf')

        for src in source_nodes:
            for tgt in target_nodes:
                try:
                    path = nx.shortest_path(G, src.id, tgt.id)
                    if len(path) < best_length:
                        best_length = len(path)
                        best_path = path
                except (nx.NetworkXNoPath, nx.NodeNotFound):
                    continue

        if not best_path:
            return None

        # 构建路径对象
        nodes = [self._nodes_cache.get(nid) for nid in best_path]
        edges = []
        for i in range(len(best_path) - 1):
            edge_data = G.edges[best_path[i], best_path[i+1]]
            edges.append(GraphEdge(
                source=best_path[i],
                target=best_path[i+1],
                relation=edge_data.get("relation", ""),
                confidence=edge_data.get("confidence", "UNKNOWN"),
                confidence_score=edge_data.get("confidence_score", 0.5),
                source_file=edge_data.get("source_file"),
            ))

        return GraphPath(
            start_node=best_path[0],
            end_node=best_path[-1],
            nodes=[n for n in nodes if n],
            edges=edges,
            length=len(best_path) - 1,
        )

    def find_api_endpoints(self, api_pattern: str) -> list[dict]:
        """
        查找 API 端点相关节点。

        Args:
            api_pattern: API 路径模式

        Returns:
            匹配的 API 端点列表

        Example:
            >>> client.find_api_endpoints("/printLabels")
            [{'method': 'getInnerLabels', 'file': 'PrintLabelsController.java', ...}]
        """
        G = self._load_graph()
        results = []

        # 查找 Controller 文件
        for node_id, node_data in G.nodes(data=True):
            source_file = node_data.get("source_file", "")
            label = node_data.get("label", "")

            if "Controller" in source_file and api_pattern.lower() in source_file.lower():
                # 提取方法名
                if label.startswith("."):
                    method_name = label[1:].replace("()", "")
                    results.append({
                        "method": method_name,
                        "file": source_file,
                        "location": node_data.get("source_location"),
                        "community": node_data.get("community"),
                    })

        return results

    def get_community_members(self, community_id: int) -> list[GraphNode]:
        """
        获取指定社区的所有成员节点。

        Args:
            community_id: 社区 ID

        Returns:
            该社区的所有节点
        """
        G = self._load_graph()
        members = []

        for node_id, node_data in G.nodes(data=True):
            if node_data.get("community") == community_id:
                members.append(self._nodes_cache.get(node_id) or GraphNode(
                    id=node_id,
                    label=node_data.get("label", ""),
                    file_type=node_data.get("file_type", "unknown"),
                    source_file=node_data.get("source_file", ""),
                    source_location=node_data.get("source_location"),
                    community=community_id,
                ))

        return members

    def trace_data_flow(
        self,
        start_keyword: str,
        end_keyword: str,
        max_depth: int = 10,
    ) -> list[GraphPath]:
        """
        追踪数据流路径。

        Args:
            start_keyword: 起始关键词
            end_keyword: 结束关键词
            max_depth: 最大搜索深度

        Returns:
            所有可能的路径列表
        """
        G = self._load_graph()

        start_nodes = self.find_nodes_by_keyword(start_keyword, limit=3)
        end_nodes = self.find_nodes_by_keyword(end_keyword, limit=3)

        if not start_nodes or not end_nodes:
            return []

        paths = []
        for src in start_nodes:
            for tgt in end_nodes:
                try:
                    for path in nx.all_simple_paths(
                        G, src.id, tgt.id, cutoff=max_depth
                    ):
                        # 构建路径对象
                        nodes = [self._nodes_cache.get(nid) for nid in path]
                        edges = []
                        for i in range(len(path) - 1):
                            edge_data = G.edges[path[i], path[i+1]]
                            edges.append(GraphEdge(
                                source=path[i],
                                target=path[i+1],
                                relation=edge_data.get("relation", ""),
                                confidence=edge_data.get("confidence", "UNKNOWN"),
                                confidence_score=edge_data.get("confidence_score", 0.5),
                                source_file=edge_data.get("source_file"),
                            ))

                        paths.append(GraphPath(
                            start_node=src.id,
                            end_node=tgt.id,
                            nodes=[n for n in nodes if n],
                            edges=edges,
                            length=len(path) - 1,
                        ))
                except (nx.NetworkXNoPath, nx.NodeNotFound):
                    continue

        # 按路径长度排序
        paths.sort(key=lambda p: p.length)
        return paths[:10]  # 返回最短的10条路径

    def query_bfs(
        self,
        keyword: str,
        depth: int = 3,
    ) -> dict:
        """
        BFS 遍历查询（广度优先，获取相关上下文）。

        Args:
            keyword: 起始关键词
            depth: 遍历深度

        Returns:
            包含遍历结果的字典
        """
        G = self._load_graph()

        start_nodes = self.find_nodes_by_keyword(keyword, limit=3)
        if not start_nodes:
            return {"error": f"No nodes found for keyword: {keyword}"}

        visited = set()
        all_nodes = []
        all_edges = []

        frontier = [n.id for n in start_nodes]

        for _ in range(depth):
            next_frontier = set()
            for node_id in frontier:
                if node_id in visited:
                    continue
                visited.add(node_id)

                node = self._nodes_cache.get(node_id)
                if node:
                    all_nodes.append(node)

                # 遍历邻居
                for neighbor in G.neighbors(node_id):
                    if neighbor not in visited:
                        next_frontier.add(neighbor)
                        edge_data = G.edges[node_id, neighbor]
                        all_edges.append(GraphEdge(
                            source=node_id,
                            target=neighbor,
                            relation=edge_data.get("relation", ""),
                            confidence=edge_data.get("confidence", "UNKNOWN"),
                            confidence_score=edge_data.get("confidence_score", 0.5),
                            source_file=edge_data.get("source_file"),
                        ))

            frontier = list(next_frontier)

        return {
            "start_keyword": keyword,
            "depth": depth,
            "nodes": all_nodes,
            "edges": all_edges,
            "total_nodes": len(all_nodes),
            "total_edges": len(all_edges),
        }


# 便捷函数
def load_graphify_client(graph_path: str) -> GraphifyClient:
    """
    加载 Graphify 图谱客户端。

    Args:
        graph_path: graph.json 文件路径

    Returns:
        GraphifyClient 实例

    Example:
        >>> client = load_graphify_client("D:/gitlab/ls-wb/graphify-out/graph.json")
        >>> client.find_nodes_by_keyword("diaphragm")
    """
    return GraphifyClient(graph_path)
