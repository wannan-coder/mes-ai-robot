from __future__ import annotations

import os
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterator


@dataclass(frozen=True)
class KnowledgeDocument:
    id: int
    source_type: str
    source_key: str
    title: str
    content: str
    tags: str
    score: float


class KnowledgeStore:
    """SQLite FTS5 knowledge store for historical cases and triage docs."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        default_path = Path(__file__).resolve().parents[1] / "data" / "diagnosis" / "diagnosis.db"
        self.db_path = Path(db_path or os.getenv("KNOWLEDGE_DB_PATH") or os.getenv("DIAGNOSIS_DB_PATH") or default_path)

    def init_schema(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS knowledge_documents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_type TEXT NOT NULL,
                    source_key TEXT NOT NULL,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    tags TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(source_type, source_key)
                )
                """
            )
            conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_documents_fts
                USING fts5(doc_id UNINDEXED, title, content, tags)
                """
            )

    def upsert_document(
        self,
        source_type: str,
        source_key: str,
        title: str,
        content: str,
        tags: list[str] | str | None = None,
    ) -> int:
        self.init_schema()
        tag_text = ", ".join(tags) if isinstance(tags, list) else (tags or "")
        now = datetime.now().isoformat()
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO knowledge_documents (
                    source_type, source_key, title, content, tags, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_type, source_key) DO UPDATE SET
                    title=excluded.title,
                    content=excluded.content,
                    tags=excluded.tags,
                    updated_at=excluded.updated_at
                """,
                (source_type, source_key, title, content, tag_text, now, now),
            )
            row = conn.execute(
                "SELECT id FROM knowledge_documents WHERE source_type = ? AND source_key = ?",
                (source_type, source_key),
            ).fetchone()
            doc_id = int(row["id"])
            conn.execute("DELETE FROM knowledge_documents_fts WHERE doc_id = ?", (doc_id,))
            conn.execute(
                "INSERT INTO knowledge_documents_fts(doc_id, title, content, tags) VALUES (?, ?, ?, ?)",
                (doc_id, title, content, tag_text),
            )
            return doc_id

    def search(self, query: str, top_k: int = 5) -> list[KnowledgeDocument]:
        self.init_schema()
        fts_query = self._to_fts_query(query)
        if not fts_query:
            return []
        with self._connection() as conn:
            try:
                rows = conn.execute(
                    """
                    SELECT
                        d.id, d.source_type, d.source_key, d.title, d.content, d.tags,
                        bm25(knowledge_documents_fts) AS score
                    FROM knowledge_documents_fts
                    JOIN knowledge_documents d ON d.id = knowledge_documents_fts.doc_id
                    WHERE knowledge_documents_fts MATCH ?
                    ORDER BY score
                    LIMIT ?
                    """,
                    (fts_query, top_k),
                ).fetchall()
            except sqlite3.OperationalError:
                return []
        return [
            KnowledgeDocument(
                id=row["id"],
                source_type=row["source_type"],
                source_key=row["source_key"],
                title=row["title"],
                content=row["content"],
                tags=row["tags"],
                score=float(row["score"]),
            )
            for row in rows
        ]

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _to_fts_query(self, query: str) -> str:
        tokens = re.findall(r"[A-Za-z0-9_./:-]+|[\u4e00-\u9fff]+", query)
        cleaned = [token.strip(" ./:-") for token in tokens if len(token.strip(" ./:-")) >= 2]
        return " OR ".join(list(dict.fromkeys(cleaned))[:12])
