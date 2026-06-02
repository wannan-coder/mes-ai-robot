#!/usr/bin/env python
"""
Graphify 图谱分析示例

演示如何使用 Graphify 客户端分析膜片代码问题。

使用方法:
    python examples/graphify_diaphragm_analysis.py
"""

import asyncio
import sys
from pathlib import Path

# 添加项目根目录到路径
sys.path.insert(0, str(Path(__file__).parent.parent))

from tools.graphify_client import GraphifyClient


def analyze_diaphragm_code(client: GraphifyClient, order_id: int):
    """
    分析膜片代码不一致问题。

    Args:
        client: Graphify 客户端
        order_id: 订单 ID
    """
    print("=" * 60)
    print("膜片代码分析报告")
    print("=" * 60)
    print()

    # 1. 图谱统计
    print("## 1. 图谱统计")
    stats = client.get_stats()
    print(f"   节点数: {stats['nodes']}")
    print(f"   边数: {stats['edges']}")
    print(f"   社区数: {stats['communities']}")
    print()

    # 2. 查找膜片相关节点
    print("## 2. 膜片相关节点")
    diaphragm_nodes = client.find_nodes_by_keyword("diaphragm", limit=20)
    print(f"   共找到 {len(diaphragm_nodes)} 个膜片相关节点:")
    for node in diaphragm_nodes[:10]:
        print(f"   - {node.label}")
        print(f"     文件: {node.source_file}")
        print(f"     位置: {node.source_location}")
        print()

    # 3. 查找 PrintLabelsService 相关方法
    print("## 3. PrintLabelsService 方法")
    printlabels_nodes = client.find_nodes_by_file("PrintLabelsServiceImpl", limit=15)
    print(f"   共找到 {len(printlabels_nodes)} 个节点:")
    for node in printlabels_nodes:
        if "()" in node.label:
            print(f"   - {node.label}")
    print()

    # 4. 查找 DiaphragmService 方法
    print("## 4. DiaphragmService 方法")
    diaphragm_service = client.find_nodes_by_file("DiaphragmServiceImpl", limit=15)
    print(f"   共找到 {len(diaphragm_service)} 个节点:")
    for node in diaphragm_service:
        if "()" in node.label:
            print(f"   - {node.label}")
    print()

    # 5. 分析 getInnerLabels 方法的上下文
    print("## 5. getInnerLabels 方法分析")
    inner_labels_nodes = client.find_nodes_by_keyword("getInnerLabels", file_type="code", limit=5)
    if inner_labels_nodes:
        node = inner_labels_nodes[0]
        context = client.get_node_context(node.id)

        print(f"   节点: {node.label}")
        print(f"   文件: {node.source_file}")
        print(f"   入度: {context.get('in_degree', 0)} (调用者数量)")
        print(f"   出度: {context.get('out_degree', 0)} (被调用数量)")
        print()

        # 显示出边（调用的方法）
        print("   调用的方法:")
        for edge in context.get("outgoing_edges", [])[:10]:
            target_label = edge.target.split("_")[-1] if "_" in edge.target else edge.target
            print(f"   - {target_label} [{edge.relation}]")
        print()

    # 6. BFS 遍历获取完整上下文
    print("## 6. PrintLabels 相关上下文 (BFS)")
    bfs_result = client.query_bfs("PrintLabels", depth=2)
    print(f"   遍历深度: {bfs_result.get('depth', 0)}")
    print(f"   发现节点: {bfs_result.get('total_nodes', 0)}")
    print(f"   发现边: {bfs_result.get('total_edges', 0)}")
    print()

    # 7. 查找 API 端点
    print("## 7. 相关 API 端点")
    apis = client.find_api_endpoints("/printLabels")
    print(f"   共找到 {len(apis)} 个端点:")
    for api in apis:
        print(f"   - {api['method']} in {api['file']}")
    print()

    # 8. 数据流追踪
    print("## 8. 数据流追踪: getInnerLabels -> Diaphragm")
    paths = client.trace_data_flow("getInnerLabels", "Diaphragm", max_depth=5)
    if paths:
        print(f"   找到 {len(paths)} 条路径:")
        for i, path in enumerate(paths[:3], 1):
            print(f"   路径 {i} (长度: {path.length}):")
            for j, node in enumerate(path.nodes[:5], 1):
                print(f"      {j}. {node.label}")
    else:
        print("   未找到直接路径")
    print()

    return {
        "stats": stats,
        "diaphragm_nodes": len(diaphragm_nodes),
        "printlabels_methods": len([n for n in printlabels_nodes if "()" in n.label]),
    }


def main():
    """主函数"""
    # 图谱路径
    graph_path = "D:/gitlab/mes-ai-coding/code/ls-wb/graphify-out/graph.json"

    # 检查文件是否存在
    if not Path(graph_path).exists():
        print(f"错误: 图谱文件不存在: {graph_path}")
        print("请先运行 graphify 生成图谱")
        sys.exit(1)

    # 创建客户端
    client = GraphifyClient(graph_path)

    # 执行分析
    result = analyze_diaphragm_code(client, order_id=199830)

    print("=" * 60)
    print("分析完成!")
    print("=" * 60)


if __name__ == "__main__":
    main()
