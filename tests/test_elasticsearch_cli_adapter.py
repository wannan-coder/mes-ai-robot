from __future__ import annotations

import json
import unittest

from tools.elasticsearch_cli_adapter import ElasticsearchCliLogSearchAdapter
from tools.log_search_adapter import LogSearchQuery


class FakeEsRunner:
    def __init__(self):
        self.calls = []

    async def run(self, args, input_text=None, timeout_seconds=30):
        self.calls.append(args)
        command = " ".join(args)
        if "indices list" in command:
            return 0, json.dumps({"success": True, "indices": [{"index": "applog-prod-2026.07.06"}]}), ""
        if "indices mappings" in command:
            return 0, json.dumps({
                "success": True,
                "mappings": {
                    "applog-prod-2026.07.06": {
                        "mappings": {
                            "properties": {
                                "@timestamp": {"type": "date"},
                                "traceId": {"type": "keyword"},
                                "serviceName": {"type": "keyword"},
                                "message": {"type": "text"},
                            }
                        }
                    }
                },
            }), ""
        if "search query" in command:
            return 0, json.dumps({
                "success": True,
                "hits": [
                    {
                        "_source": {
                            "@timestamp": "2026-07-06T10:00:00Z",
                            "traceId": "trace-1",
                            "serviceName": "dentalx-backend",
                            "message": "Data too long for column",
                        }
                    }
                ],
            }), ""
        return 1, "", "unexpected"


class ElasticsearchCliAdapterTest(unittest.IsolatedAsyncioTestCase):
    async def test_discovers_fields_and_searches_logs(self):
        adapter = ElasticsearchCliLogSearchAdapter(
            cli_path="es-cli",
            instance="aliyun-ops-es-applog-prod",
            config_path=".es.cli.config",
            runner=FakeEsRunner(),
        )

        hits = await adapter.search(LogSearchQuery(
            time_window="今天上午",
            keywords=["Data too long"],
            trace_id="trace-1",
            limit=5,
        ))

        self.assertEqual("trace-1", hits[0].trace_id)
        self.assertEqual("dentalx-backend", hits[0].service)
        self.assertIn("Data too long", hits[0].message)
        self.assertEqual("@timestamp", adapter.profile.time_field)
        self.assertEqual("traceId", adapter.profile.trace_field)
        self.assertEqual("serviceName", adapter.profile.service_field)
        self.assertEqual("message", adapter.profile.message_field)


if __name__ == "__main__":
    unittest.main()
