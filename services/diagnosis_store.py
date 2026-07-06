from __future__ import annotations

import json
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from models.support_diagnosis_models import DiagnosisResponse, Evidence, InvestigationCase


class DiagnosisStore:
    """SQLite-backed case/evidence/tool-call store for diagnosis audit."""

    LOW_SIGNAL_TOKENS = {
        "今天", "上午", "下午", "晚上", "凌晨", "昨日", "昨天", "最近", "刚才",
        "今天上午", "今天下午", "今天晚上", "昨天上午", "昨天下午", "昨天晚上",
        "报错", "失败", "异常", "问题", "提交", "请求", "接口", "提示",
        "data", "error", "failed", "exception",
    }

    def __init__(self, db_path: str | Path | None = None) -> None:
        default_path = Path(__file__).resolve().parents[1] / "data" / "diagnosis" / "diagnosis.db"
        self.db_path = Path(db_path or os.getenv("DIAGNOSIS_DB_PATH") or default_path)

    def init_schema(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS diagnosis_cases (
                    case_id TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    user_input TEXT NOT NULL,
                    symptom TEXT,
                    stage TEXT,
                    confidence TEXT,
                    entities_json TEXT NOT NULL,
                    missing_slots_json TEXT NOT NULL,
                    response_json TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS diagnosis_evidence (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_id TEXT NOT NULL,
                    evidence_id TEXT NOT NULL,
                    type TEXT NOT NULL,
                    source TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    content_json TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS diagnosis_tool_calls (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_id TEXT,
                    tool_name TEXT NOT NULL,
                    allowed INTEGER NOT NULL,
                    success INTEGER NOT NULL,
                    duration_ms INTEGER NOT NULL,
                    error TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )

    def save_case(self, case: InvestigationCase, response: DiagnosisResponse | None = None) -> None:
        self.init_schema()
        now = datetime.now().isoformat()
        response_json = response.model_dump_json() if response else None
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO diagnosis_cases (
                    case_id, source, user_input, symptom, stage, confidence,
                    entities_json, missing_slots_json, response_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(case_id) DO UPDATE SET
                    source=excluded.source,
                    user_input=excluded.user_input,
                    symptom=excluded.symptom,
                    stage=excluded.stage,
                    confidence=excluded.confidence,
                    entities_json=excluded.entities_json,
                    missing_slots_json=excluded.missing_slots_json,
                    response_json=excluded.response_json,
                    updated_at=excluded.updated_at
                """,
                (
                    case.case_id,
                    case.source,
                    case.user_input,
                    case.symptom,
                    case.stage,
                    case.confidence,
                    json.dumps(case.entities, ensure_ascii=False),
                    json.dumps(case.missing_slots, ensure_ascii=False),
                    response_json,
                    now,
                    now,
                ),
            )

    def save_evidence(self, case_id: str, evidence_items: list[Evidence]) -> None:
        self.init_schema()
        with self._connection() as conn:
            conn.execute("DELETE FROM diagnosis_evidence WHERE case_id = ?", (case_id,))
            conn.executemany(
                """
                INSERT INTO diagnosis_evidence (
                    case_id, evidence_id, type, source, summary, content_json, confidence, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        case_id,
                        item.evidence_id,
                        item.type,
                        item.source,
                        item.summary,
                        json.dumps(item.content, ensure_ascii=False, default=str),
                        item.confidence,
                        item.created_at,
                    )
                    for item in evidence_items
                ],
            )

    def save_tool_call(
        self,
        tool_name: str,
        allowed: bool,
        success: bool,
        duration_ms: int,
        error: str | None = None,
        case_id: str | None = None,
    ) -> None:
        self.init_schema()
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO diagnosis_tool_calls (
                    case_id, tool_name, allowed, success, duration_ms, error, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    case_id,
                    tool_name,
                    int(allowed),
                    int(success),
                    duration_ms,
                    error,
                    datetime.now().isoformat(),
                ),
            )

    def get_case(self, case_id: str) -> dict[str, Any] | None:
        self.init_schema()
        with self._connection() as conn:
            case = conn.execute("SELECT * FROM diagnosis_cases WHERE case_id = ?", (case_id,)).fetchone()
            if not case:
                return None
            evidence = conn.execute(
                "SELECT * FROM diagnosis_evidence WHERE case_id = ? ORDER BY id",
                (case_id,),
            ).fetchall()
            return {
                **dict(case),
                "entities": json.loads(case["entities_json"]),
                "missing_slots": json.loads(case["missing_slots_json"]),
                "evidence": [self._row_to_evidence(row) for row in evidence],
            }

    def find_recent_cases(self, limit: int = 10) -> list[dict[str, Any]]:
        self.init_schema()
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT * FROM diagnosis_cases ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(row) for row in rows]


    def search_similar_cases(self, query: str, entities: dict[str, str] | None = None, limit: int = 5) -> list[dict[str, Any]]:
        self.init_schema()
        tokens = self._similarity_tokens(query, entities or {})
        if not tokens:
            return []
        query_type = self._issue_type(" ".join([query, *[str(value) for value in (entities or {}).values()]]))
        with self._connection() as conn:
            rows = conn.execute(
                """
                SELECT case_id, user_input, symptom, entities_json, updated_at
                FROM diagnosis_cases
                ORDER BY updated_at DESC
                LIMIT 200
                """
            ).fetchall()
        scored: list[dict[str, Any]] = []
        for row in rows:
            row_dict = dict(row)
            fields = {
                "user_input": row_dict.get("user_input") or "",
                "symptom": row_dict.get("symptom") or "",
                "entities": row_dict.get("entities_json") or "",
            }
            row_type = self._issue_type(" ".join(str(value) for value in fields.values()))
            if query_type and row_type and query_type != row_type:
                continue
            matched_fields = []
            score = 0
            for field, text in fields.items():
                text_lower = str(text).lower()
                matches = sum(1 for token in tokens if token in text_lower)
                if matches:
                    matched_fields.append(field)
                    score += matches
            if score <= 0:
                continue
            scored.append({
                "case_id": row_dict["case_id"],
                "summary": row_dict.get("symptom") or row_dict.get("user_input"),
                "matched_fields": matched_fields,
                "updated_at": row_dict.get("updated_at"),
                "score": score,
            })
        scored.sort(key=lambda item: (item["score"], item.get("updated_at") or ""), reverse=True)
        return scored[:limit]
    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _row_to_evidence(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "evidence_id": row["evidence_id"],
            "type": row["type"],
            "source": row["source"],
            "summary": row["summary"],
            "content": json.loads(row["content_json"]),
            "confidence": row["confidence"],
            "created_at": row["created_at"],
        }

    def _similarity_tokens(self, query: str, entities: dict[str, str]) -> list[str]:
        raw_parts = [query, *[str(value) for value in entities.values() if value]]
        tokens = re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]+", " ".join(raw_parts).lower())
        cleaned = [
            token for token in tokens
            if len(token) >= 2 and token not in self.LOW_SIGNAL_TOKENS and not any(token == value for value in self.LOW_SIGNAL_TOKENS)
        ]
        return list(dict.fromkeys(cleaned))[:16]

    def _issue_type(self, text: str) -> str:
        lower = text.lower()
        if "data too long" in lower or "clinical_situation" in lower or "clinicalsituation" in lower or "字段" in text:
            return "field_length"
        if "timeout" in lower or "超时" in text or "threshold" in lower:
            return "timeout"
        return ""

    def _response_summary(self, response_json: str | None) -> str:
        if not response_json:
            return ""
        try:
            data = json.loads(response_json)
        except json.JSONDecodeError:
            return ""
        if isinstance(data, dict):
            return str(data.get("summary") or "")
        return ""
