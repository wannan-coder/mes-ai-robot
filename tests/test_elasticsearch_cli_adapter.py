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


class FailingSearchRunner(FakeEsRunner):
    async def run(self, args, input_text=None, timeout_seconds=30):
        self.calls.append(args)
        command = " ".join(args)
        if "indices list" in command:
            return 0, json.dumps({"success": True, "indices": [{"index": "applog_ares-api_2026-07-06"}]}), ""
        if "indices mappings" in command:
            return 0, json.dumps({
                "success": True,
                "mappings": {
                    "applog_ares-api_2026-07-06": {
                        "mappings": {
                            "properties": {
                                "@timestamp": {"type": "date"},
                                "fields": {"properties": {"app": {"type": "keyword"}}},
                                "rest_message": {"type": "text"},
                            }
                        }
                    }
                },
            }), ""
        if "search query" in command:
            return 0, json.dumps({"success": False, "error": "unknown query [query]"}), ""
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

    async def test_build_query_returns_inner_query_body(self):
        adapter = ElasticsearchCliLogSearchAdapter(
            cli_path="es-cli",
            instance="aliyun-ops-es-applog-prod",
            runner=FakeEsRunner(),
        )

        await adapter.search(LogSearchQuery(time_window="今天上午", keywords=["timeout"], limit=5))
        search_call = [call for call in adapter.runner.calls if "search" in call and "query" in call][-1]
        query_json = search_call[search_call.index("--query") + 1]
        body = json.loads(query_json)

        self.assertIn("bool", body)
        self.assertNotIn("query", body)

    async def test_success_false_is_reported_as_query_failure(self):
        adapter = ElasticsearchCliLogSearchAdapter(
            cli_path="es-cli",
            instance="aliyun-ops-es-applog-prod",
            runner=FailingSearchRunner(),
        )

        with self.assertRaisesRegex(RuntimeError, "unknown query"):
            await adapter.search(LogSearchQuery(time_window="今天上午", keywords=["timeout"], limit=5))

    async def test_discovers_real_applog_field_candidates(self):
        adapter = ElasticsearchCliLogSearchAdapter(
            cli_path="es-cli",
            instance="aliyun-ops-es-applog-prod",
            runner=FailingSearchRunner(),
        )

        profile = await adapter.discover_profile()

        self.assertEqual("fields.app", profile.service_field)
        self.assertEqual("rest_message", profile.message_field)

    def test_time_range_supports_recent_half_hour(self):
        adapter = ElasticsearchCliLogSearchAdapter(
            cli_path="es-cli",
            instance="aliyun-ops-es-applog-prod",
            runner=FakeEsRunner(),
        )

        half_hour = adapter._time_range("最近半小时")
        thirty_minutes = adapter._time_range("最近30分钟")

        self.assertIsNotNone(half_hour)
        self.assertIsNotNone(thirty_minutes)
        self.assertIn("gte", half_hour)
        self.assertIn("gte", thirty_minutes)


if __name__ == "__main__":
    unittest.main()
