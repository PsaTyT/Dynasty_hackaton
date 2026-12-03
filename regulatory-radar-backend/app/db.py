# db.py — rabota s sqlite (baza dokumentov)
import sqlite3
import threading
from datetime import datetime, timezone

from .config import DB_PATH

_lock = threading.Lock()


def sejchas_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def _zapros(sql, params=(), fetch=None):
    """Uni-versalnyj zapros. fetch: 'one' | 'all' | None."""
    with _lock:
        conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            cur = conn.execute(sql, params)
            if fetch == "one":
                res = cur.fetchone()
            elif fetch == "all":
                res = cur.fetchall()
            else:
                res = None
            conn.commit()
            return res
        finally:
            conn.close()


def init_db():
    _zapros(
        """
        CREATE TABLE IF NOT EXISTS documents (
            id TEXT PRIMARY KEY,
            original_name TEXT NOT NULL,
            stored_name TEXT NOT NULL,
            ext TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            mime TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            pages_or_paras INTEGER,
            error TEXT,
            created_at TEXT NOT NULL
        )
        """
    )


def insert_doc(doc: dict):
    _zapros(
        """
        INSERT INTO documents
            (id, original_name, stored_name, ext, size_bytes, mime, status, pages_or_paras, error, created_at)
        VALUES
            (:id, :original_name, :stored_name, :ext, :size_bytes, :mime, :status, :pages_or_paras, :error, :created_at)
        """,
        doc,
    )


def get_doc(doc_id: str):
    row = _zapros("SELECT * FROM documents WHERE id = ?", (doc_id,), fetch="one")
    return dict(row) if row else None


def list_docs():
    rows = _zapros("SELECT * FROM documents ORDER BY created_at DESC", fetch="all")
    return [dict(r) for r in rows]


def set_status(doc_id: str, status: str, error: str | None = None):
    _zapros(
        "UPDATE documents SET status = ?, error = ? WHERE id = ?",
        (status, error, doc_id),
    )


def delete_doc(doc_id: str):
    _zapros("DELETE FROM documents WHERE id = ?", (doc_id,))
