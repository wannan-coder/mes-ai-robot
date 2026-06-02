"""
Graphify 知识图谱工具 - 用于问题分析中定位相关代码模块

提供原子化工具接口，供 OnlineIssueTroubleshootingAgent 按需调用。
"""

from __future__ import annotations

import os
from typing import Any

from tools.graphify_client import GraphifyClient, GraphNode, GraphPath


class GraphifyTool:
    """Graphify 知识图谱导航工具

    帮助定位问题相关的代码模块、追踪数据流、发现模块关系。

    使用场景：
    - 用户提到某个业务概念（膜片、订单状态、物流）时，查找相关代码模块
    - 需要理解数据在不同方法间的流转路径
    - 需要发现相关模块（同一社区）
    """

    def __init__(self, graph_path: str | None = None):
        """
        初始化 Graphify 工具。

        Args:
            graph_path: graph.json 文件路径，默认从环境变量读取
        """
        self.graph_path = graph_path or os.getenv(
            "GRAPHIFY_GRAPH_PATH",
            "D:/gitlab/mes-ai-coding/code/ls-wb/graphify-out/graph.json"
        )
        self._client: GraphifyClient | None = None

    def _get_client(self) -> GraphifyClient:
        """获取 Graphify 客户端（延迟加载）"""
        if self._client is None:
            self._client = GraphifyClient(self.graph_path)
        return self._client

    async def find_related_modules(self, keywords: list[str]) -> list[dict]:
        """
        根据关键词查找相关代码模块。

        Args:
            keywords: 关键词列表（如 ["diaphragm", "code", "label"]）

        Returns:
            匹配的模块列表，每个包含：
            - id: 节点 ID
            - label: 节点标签（方法名、类名）
            - source_file: 源文件路径
            - file_type: 文件类型
            - community: 社区 ID

        Example:
            >>> tool.find_related_modules(["diaphragm"])
            [{'id': '...', 'label': 'getDiaphragmDtoInfoV1', 'source_file': 'DiaphragmServiceImpl.java', ...}]
        """
        client = self._get_client()
        results = []

        for keyword in keywords:
            nodes = client.find_nodes_by_keyword(keyword, limit=20)
            for node in nodes:
                results.append({
                    "id": node.id,
                    "label": node.label,
                    "source_file": node.source_file,
                    "file_type": node.file_type,
                    "community": node.community,
                    "keyword_matched": keyword,
                })

        # 去重
        seen = set()
        unique_results = []
        for r in results:
            if r["id"] not in seen:
                seen.add(r["id"])
                unique_results.append(r)

        return unique_results[:50]

    async def trace_data_flow(
        self,
        source_keyword: str,
        target_keyword: str,
    ) -> list[dict]:
        """
        追踪数据在代码中的流转路径。

        Args:
            source_keyword: 起始关键词（如 "getInnerLabels"）
            target_keyword: 目标关键词（如 "diaphragmCode"）

        Returns:
            路径列表，每条路径包含：
            - start_node: 起点
            - end_node: 终点
            - nodes: 经过的节点
            - edges: 经过的边（调用关系）
            - length: 路径长度

        Example:
            >>> tool.trace_data_flow("getInnerLabels", "diaphragmCode")
            [{'start_node': 'getInnerLabels', 'end_node': 'diaphragmCode', 'nodes': [...], 'length': 3}]
        """
        client = self._get_client()
        paths = client.trace_data_flow(source_keyword, target_keyword)

        return [
            {
                "start_node": p.start_node,
                "end_node": p.end_node,
                "nodes": [
                    {
                        "id": n.id,
                        "label": n.label,
                        "source_file": n.source_file,
                    }
                    for n in p.nodes
                ],
                "edges": [
                    {
                        "source": e.source,
                        "target": e.target,
                        "relation": e.relation,
                    }
                    for e in p.edges
                ],
                "length": p.length,
            }
            for p in paths
        ]

    async def find_api_handlers(self, api_pattern: str) -> list[dict]:
        """
        查找 API 路由处理方法。

        Args:
            api_pattern: API 路径模式（如 "/printLabels"）

        Returns:
            API 处理方法列表，每个包含：
            - method: 方法名
            - file: Controller 文件路径
            - location: 源码位置
            - community: 社区 ID

        Example:
            >>> tool.find_api_handlers("/printLabels")
            [{'method': 'getInnerLabels', 'file': 'PrintLabelsController.java', ...}]
        """
        client = self._get_client()
        return client.find_api_endpoints(api_pattern)

    async def get_module_context(self, node_id: str) -> dict:
        """
        获取模块的上下文信息。

        Args:
            node_id: 节点 ID 或关键词

        Returns:
            模块上下文：
            - node: 节点信息
            - incoming_edges: 入边（谁调用了它）
            - outgoing_edges: 出边（它调用了谁）
            - degree: 连接度

        Example:
            >>> tool.get_module_context("getInnerLabels")
            {'node': {...}, 'incoming_edges': [...], 'outgoing_edges': [...]}
        """
        client = self._get_client()
        context = client.get_node_context(node_id)

        if "error" in context:
            return context

        # 简化输出
        return {
            "node": {
                "id": context["node"].id,
                "label": context["node"].label,
                "source_file": context["node"].source_file,
            },
            "incoming_edges": [
                {
                    "source": e.source,
                    "relation": e.relation,
                }
                for e in context["incoming_edges"]
            ],
            "outgoing_edges": [
                {
                    "target": e.target,
                    "relation": e.relation,
                }
                for e in context["outgoing_edges"]
            ],
            "degree": context["degree"],
            "in_degree": context["in_degree"],
            "out_degree": context["out_degree"],
        }

    async def query_bfs(self, keyword: str, depth: int = 3) -> dict:
        """
        BFS 遍历查询（获取相关上下文）。

        Args:
            keyword: 起始关键词
            depth: 遍历深度

        Returns:
            BFS 遍历结果，包含所有相关节点和边

        Example:
            >>> tool.query_bfs("diaphragm", depth=2)
            {'nodes': [...], 'edges': [...], 'total_nodes': 15}
        """
        client = self._get_client()
        result = client.query_bfs(keyword, depth)

        if "error" in result:
            return result

        return {
            "start_keyword": result["start_keyword"],
            "depth": result["depth"],
            "nodes": [
                {
                    "id": n.id,
                    "label": n.label,
                    "source_file": n.source_file,
                }
                for n in result["nodes"]
            ],
            "edges": [
                {
                    "source": e.source,
                    "target": e.target,
                    "relation": e.relation,
                }
                for e in result["edges"]
            ],
            "total_nodes": result["total_nodes"],
            "total_edges": result["total_edges"],
        }

    def get_stats(self) -> dict:
        """获取图谱统计信息"""
        client = self._get_client()
        return client.get_stats()


def create_graphify_tool(graph_path: str | None = None) -> GraphifyTool:
    """创建 Graphify 工具实例"""
    return GraphifyTool(graph_path)