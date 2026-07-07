from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from tools.cli_runner import SubprocessCliRunner
from tools.log_search_adapter import LogHit, LogSearchAdapter, LogSearchQuery


@dataclass
class LogIndexProfile:
    index: str
    time_field: str = "@timestamp"
    trace_field: str = "traceId"
    service_field: str = "serviceName"
    message_field: str = "message"


class ElasticsearchCliLogSearchAdapter(LogSearchAdapter):
    TIME_CANDIDATES = ("@timestamp", "timestamp", "log_time", "time", "create_time")
    TRACE_CANDIDATES = ("traceId", "trace_id", "tid", "TID", "requestId", "request_id")
    SERVICE_CANDIDATES = ("serviceName", "service", "appName", "app_name", "app", "fields.app", "application", "kubernetes.labels.app")
    MESSAGE_CANDIDATES = ("rest_message", "message", "msg", "content", "stacktrace", "log")

    def __init__(
        self,
        cli_path: str | None = None,
        instance: str | None = None,
        config_path: str | None = None,
        runner: Any | None = None,
        profile_path: str | Path | None = None,
        timeout_seconds: float = 30,
    ) -> None:
        self.cli_path = cli_path if cli_path is not None else os.getenv("ES_CLI_PATH", "")
        self.instance = instance if instance is not None else os.getenv("ES_CLI_INSTANCE", "")
        self.config_path = config_path if config_path is not None else os.getenv("ES_CLI_CONFIG_PATH", "")
        default_profile = Path(__file__).resolve().parents[1] / "data" / "diagnosis" / "log_profile.json"
        self.profile_path = Path(profile_path or os.getenv("LOG_ES_PROFILE_PATH") or default_profile)
        self.runner = runner or SubprocessCliRunner()
        self.timeout_seconds = timeout_seconds
        self.profile: LogIndexProfile | None = None if (runner is not None and profile_path is None) else self._load_profile()

    @property
    def configured(self) -> bool:
        return bool(self.cli_path and self.instance)

    async def search(self, query: LogSearchQuery) -> list[LogHit]:
        if not self.configured:
            return []
        profile = self.profile
        if profile is not None and not await self._profile_usable(profile):
            self.profile = None
            profile = None
        profile = profile or await self.discover_profile()
        if profile is None:
            return []
        body = self._build_query(profile, query)
        data = await self._run_json([
            "search", "query",
            "-i", self.instance,
            "--index", profile.index,
            "--query", json.dumps(body, ensure_ascii=False),
            "--size", str(min(query.limit, 100)),
            "--output", "json",
        ])
        return self._hits_from_response(data, profile, query.limit)

    async def _profile_usable(self, profile: LogIndexProfile) -> bool:
        try:
            mappings = await self._mapping(profile.index)
            fields = self._flatten_properties(mappings)
        except Exception:
            return False
        if not fields:
            return False
        return any(field in fields for field in (profile.time_field, profile.message_field, profile.service_field, profile.trace_field))

    async def discover_profile(self) -> LogIndexProfile | None:
        configured_index = os.getenv("LOG_ES_INDEX", "")
        candidates = [configured_index] if configured_index else await self._candidate_indices()
        for index in candidates[:8]:
            mappings = await self._mapping(index)
            fields = self._flatten_properties(mappings)
            if not fields:
                continue
            profile = LogIndexProfile(
                index=self._query_index(index),
                time_field=self._choose(fields, self.TIME_CANDIDATES, preferred_type="date") or "@timestamp",
                trace_field=self._choose(fields, self.TRACE_CANDIDATES) or "traceId",
                service_field=self._choose(fields, self.SERVICE_CANDIDATES) or "serviceName",
                message_field=self._choose_message(fields) or "message",
            )
            self.profile = profile
            self._save_profile(profile)
            return profile
        return None

    def _query_index(self, discovered_index: str) -> str:
        configured = os.getenv("LOG_ES_INDEX", "")
        if configured:
            return configured
        if discovered_index.startswith("applog_"):
            return "applog_*"
        return discovered_index
    async def _candidate_indices(self) -> list[str]:
        data = await self._run_json(["indices", "list", "-i", self.instance, "--output", "json"])
        raw_indices = data.get("indices", data.get("data", data if isinstance(data, list) else []))
        names = []
        for item in raw_indices:
            if isinstance(item, dict):
                name = str(item.get("index") or item.get("name") or "")
            else:
                name = str(item)
            if name:
                names.append(name)
        scored = sorted(
            ((self._index_score(name), name) for name in names),
            key=lambda item: item[0],
            reverse=True,
        )
        log_like = [name for score, name in scored if score > 0]
        return log_like or names[:8]

    def _index_score(self, name: str) -> int:
        lower = name.lower()
        score = 0
        if "applog" in lower:
            score += 80
        if "log" in lower:
            score += 50
        if "app" in lower:
            score += 20
        if "prod" in lower:
            score += 10
        if "trace" in lower:
            score += 8
        if any(noise in lower for noise in ("diagnosis", "metric", "monitor", "audit")):
            score -= 35
        return score

    def _choose_message(self, fields: dict[str, str]) -> str | None:
        lower_map = {key.lower(): key for key in fields}
        for candidate in self.MESSAGE_CANDIDATES:
            exact = lower_map.get(candidate.lower())
            if exact:
                return exact
        for key, field_type in fields.items():
            if field_type in {"text", "match_only_text"} and not key.startswith("@") and key.lower() not in {"app", "app_name", "logger", "severity", "machine"}:
                return key
        for key, field_type in fields.items():
            leaf = key.lower().split(".")[-1]
            if field_type == "keyword" and leaf in {"message", "msg", "content", "log"}:
                return key
        return None
    async def _mapping(self, index: str) -> dict[str, Any]:
        return await self._run_json(["indices", "mappings", "-i", self.instance, "--index", index, "--output", "json"])

    async def _run_json(self, args: list[str]) -> Any:
        full_args = [self.cli_path]
        if self.config_path:
            full_args.extend(["--config", self.config_path])
        full_args.extend(args)
        code, stdout, stderr = await self.runner.run(full_args, timeout_seconds=self.timeout_seconds)
        if code != 0:
            raise RuntimeError(stderr.strip() or stdout.strip() or "elasticsearch cli failed")
        data = json.loads(stdout.strip() or "{}")
        if isinstance(data, dict) and data.get("success") is False:
            message = data.get("error") or data.get("message") or stdout.strip() or "elasticsearch cli failed"
            raise RuntimeError(str(message))
        return data

    def _flatten_properties(self, mappings: Any) -> dict[str, str]:
        payload = mappings.get("mappings", mappings.get("data", mappings)) if isinstance(mappings, dict) else {}
        fields: dict[str, str] = {}

        def walk(prefix: str, node: dict[str, Any]) -> None:
            props = node.get("properties", {}) if isinstance(node, dict) else {}
            for name, value in props.items():
                path = f"{prefix}.{name}" if prefix else str(name)
                if isinstance(value, dict):
                    if "type" in value:
                        fields[path] = str(value.get("type") or "")
                    walk(path, value)

        if isinstance(payload, dict):
            for value in payload.values():
                if isinstance(value, dict):
                    walk("", value.get("mappings", value))
            walk("", payload)
        return fields

    def _choose(self, fields: dict[str, str], candidates: tuple[str, ...], preferred_type: str | None = None) -> str | None:
        lower_map = {key.lower(): key for key in fields}
        for candidate in candidates:
            exact = lower_map.get(candidate.lower())
            if exact and (preferred_type is None or fields.get(exact) == preferred_type):
                return exact
        for key, field_type in fields.items():
            key_lower = key.lower()
            if preferred_type is not None and field_type != preferred_type:
                continue
            if any(candidate.lower() in key_lower for candidate in candidates):
                return key
        return None

    def _build_query(self, profile: LogIndexProfile, query: LogSearchQuery) -> dict[str, Any]:
        filters: list[dict[str, Any]] = []
        time_range = self._time_range(query.time_window)
        if time_range:
            filters.append({"range": {profile.time_field: time_range}})
        if query.trace_id:
            filters.append({"term": {profile.trace_field: query.trace_id}})
        if query.request_id:
            filters.append({"term": {profile.trace_field: query.request_id}})
        if query.service:
            filters.append({"term": {profile.service_field: query.service}})
        must = [{"multi_match": {"query": keyword, "fields": [profile.message_field, "*"], "lenient": True}} for keyword in query.keywords if keyword]
        return {"bool": {"filter": filters, "must": must or [{"match_all": {}}]}}

    def _time_range(self, time_window: str) -> dict[str, str] | None:
        now = datetime.now(timezone.utc)
        if not time_window:
            return {"gte": (now - timedelta(hours=24)).isoformat(), "lte": now.isoformat()}
        if "最近半小时" in time_window:
            return {"gte": (now - timedelta(minutes=30)).isoformat(), "lte": now.isoformat()}
        relative = re.search(r"最近\s*(\d+)\s*(分钟|小时|天)", time_window)
        if relative:
            amount = int(relative.group(1))
            unit = relative.group(2)
            delta = timedelta(minutes=amount) if unit == "分钟" else timedelta(hours=amount) if unit == "小时" else timedelta(days=amount)
            return {"gte": (now - delta).isoformat(), "lte": now.isoformat()}
        if "最近2小时" in time_window:
            return {"gte": (now - timedelta(hours=2)).isoformat(), "lte": now.isoformat()}
        if "最近24小时" in time_window:
            return {"gte": (now - timedelta(hours=24)).isoformat(), "lte": now.isoformat()}
        if any(token in time_window for token in ("今天", "上午", "下午", "刚才")):
            return {"gte": (now - timedelta(hours=12)).isoformat(), "lte": now.isoformat()}
        if any(token in time_window for token in ("昨天", "昨日")):
            return {"gte": (now - timedelta(days=2)).isoformat(), "lte": (now - timedelta(days=1)).isoformat()}
        return {"gte": (now - timedelta(hours=24)).isoformat(), "lte": now.isoformat()}

    def _hits_from_response(self, data: Any, profile: LogIndexProfile, limit: int) -> list[LogHit]:
        rows = data.get("hits", data.get("data", data if isinstance(data, list) else [])) if isinstance(data, dict) else []
        if isinstance(rows, dict):
            rows = rows.get("hits", [])
        hits: list[LogHit] = []
        for row in rows[:limit]:
            source = row.get("_source", row) if isinstance(row, dict) else {}
            if not isinstance(source, dict):
                continue
            hits.append(LogHit(
                service=str(self._nested(source, profile.service_field) or ""),
                trace_id=str(self._nested(source, profile.trace_field) or ""),
                timestamp=str(self._nested(source, profile.time_field) or ""),
                message=str(self._nested(source, profile.message_field) or ""),
                raw=source,
            ))
        return hits

    def _nested(self, source: dict[str, Any], field: str) -> Any:
        if field in source:
            return source[field]
        current: Any = source
        for part in field.split("."):
            if not isinstance(current, dict):
                return None
            current = current.get(part)
        return current

    def _load_profile(self) -> LogIndexProfile | None:
        if not self.profile_path.exists():
            return None
        try:
            data = json.loads(self.profile_path.read_text(encoding="utf-8"))
            if data.get("instance") and data.get("instance") != self.instance:
                return None
            return LogIndexProfile(
                index=str(data["index"]),
                time_field=str(data.get("time_field") or "@timestamp"),
                trace_field=str(data.get("trace_field") or "traceId"),
                service_field=str(data.get("service_field") or "serviceName"),
                message_field=str(data.get("message_field") or "message"),
            )
        except Exception:
            return None

    def _save_profile(self, profile: LogIndexProfile) -> None:
        self.profile_path.parent.mkdir(parents=True, exist_ok=True)
        self.profile_path.write_text(json.dumps({"instance": self.instance, **profile.__dict__}, ensure_ascii=False, indent=2), encoding="utf-8")


def create_elasticsearch_cli_adapter_from_env() -> ElasticsearchCliLogSearchAdapter | None:
    if os.getenv("LOG_SEARCH_AUTO_ENABLED", "true").lower() not in {"1", "true", "yes", "on"}:
        return None
    if not (os.getenv("ES_CLI_PATH") and os.getenv("ES_CLI_INSTANCE")):
        return None
    return ElasticsearchCliLogSearchAdapter()



