from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tools.graphify_client import GraphifyClient
from tools.graphify_tool import GraphifyTool


class GraphifyIndexTest(unittest.IsolatedAsyncioTestCase):
    def _write_graph(self, root: Path, directed: bool = True) -> Path:
        graph_path = root / "graph.json"
        graph_path.write_text(json.dumps({
            "directed": directed,
            "multigraph": False,
            "nodes": [
                {"id": "n1", "label": "clinical_situation_handler", "file_type": "code", "source_file": "VisitService.java", "community": 1},
                {"id": "n2", "label": "AcePatientsVisitMapper", "file_type": "code", "source_file": "AcePatientsVisitMapper.xml", "community": 1},
            ],
            "links": [
                {"source": "n1", "target": "n2", "relation": "CALLS", "confidence": "HIGH", "confidence_score": 0.9}
            ],
        }), encoding="utf-8")
        return graph_path

    async def test_index_lookup_and_one_hop_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            graph_path = self._write_graph(Path(tmp))
            client = GraphifyClient(str(graph_path))

            nodes = client.find_nodes_by_keyword("clinical_situation")
            context = client.get_one_hop_context(nodes[0].id)

            self.assertEqual("n1", nodes[0].id)
            self.assertEqual(1, len(context["neighbors"]))
            self.assertEqual("n2", context["neighbors"][0]["node_id"])

    async def test_undirected_graph_lookup_and_one_hop_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            graph_path = self._write_graph(Path(tmp), directed=False)
            client = GraphifyClient(str(graph_path))

            nodes = client.find_nodes_by_keyword("clinical_situation")
            context = client.get_one_hop_context(nodes[0].id)

            self.assertEqual("n1", nodes[0].id)
            self.assertEqual(1, len(context["neighbors"]))
            self.assertEqual("n2", context["neighbors"][0]["node_id"])
            self.assertEqual(1, context["degree"])

    async def test_tool_returns_neighbors_in_modules(self):
        with tempfile.TemporaryDirectory() as tmp:
            graph_path = self._write_graph(Path(tmp))
            modules = await GraphifyTool(str(graph_path)).find_related_modules(["clinical_situation"])

            self.assertEqual("clinical_situation_handler", modules[0]["label"])
            self.assertIn("neighbors", modules[0])
            self.assertIn("VisitService.java", modules[0]["source_files"])



    async def test_required_node_health_reports_stale_graph(self):
        with tempfile.TemporaryDirectory() as tmp:
            graph_path = self._write_graph(Path(tmp))
            health = GraphifyTool(str(graph_path)).check_required_nodes(["clinical_situation_handler", "DiagnosisRuntimeGraph"])

            self.assertEqual("stale", health["status"])
            self.assertTrue(health["required_nodes"]["clinical_situation_handler"])
            self.assertFalse(health["required_nodes"]["DiagnosisRuntimeGraph"])
            self.assertIn("DiagnosisRuntimeGraph", health["missing_nodes"])

if __name__ == "__main__":
    unittest.main()
