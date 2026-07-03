from __future__ import annotations

import unittest

from scripts.support_diagnosis_readiness import build_readiness


class SupportDiagnosisReadinessTest(unittest.TestCase):
    def _health(self, graphify_status="ok", backend="sequential"):
        return {
            "runtime": {"backend": backend, "langgraph_available": backend == "langgraph"},
            "graphify": {"status": graphify_status, "required_nodes": {"DiagnosisRuntimeGraph": True}},
            "log_search": {"configured": False},
            "mcp_registry": {"configured_servers": []},
            "security_defaults": {"secrets_exposed": False},
        }

    def test_ready_when_required_gates_pass(self):
        readiness = build_readiness(self._health())

        self.assertEqual("ok", readiness["status"])
        self.assertTrue(readiness["required"]["graphify_graph_ready"])
        self.assertFalse(readiness["optional"]["log_search_configured"])

    def test_degraded_when_graphify_is_stale(self):
        readiness = build_readiness(self._health(graphify_status="stale"))

        self.assertEqual("degraded", readiness["status"])
        self.assertFalse(readiness["required"]["graphify_graph_ready"])


if __name__ == "__main__":
    unittest.main()