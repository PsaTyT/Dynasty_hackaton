# db.py — baza RegRadar: polzovateli, organizacii, chlenstvo, sessii, dokumenty
import sqlite3
import threading
from datetime import datetime, timezone

from .config import DB_PATH

_lock = threading.Lock()


def sejchas_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def _zapros(sql, params=(), fetch=None):
    """Uni-versalnyj zapros. fetch: 'one' | 'all' | 'scalar' | None."""
    with _lock:
        conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            cur = conn.execute(sql, params)
            if fetch == "one":
                res = cur.fetchone()
            elif fetch == "all":
                res = cur.fetchall()
            elif fetch == "scalar":
                row = cur.fetchone()
                res = row[0] if row else None
            else:
                res = None
            conn.commit()
            return res
        finally:
            conn.close()


def init_db():
    _zapros(
        """
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            display_name TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    _zapros(
        """
        CREATE TABLE IF NOT EXISTS organizations (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            inn TEXT,
            created_by TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    _zapros(
        """
        CREATE TABLE IF NOT EXISTS memberships (
            user_id TEXT NOT NULL,
            org_id TEXT NOT NULL,
            role TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (user_id, org_id)
        )
        """
    )
    _zapros(
        """
        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL
        )
        """
    )
    _zapros(
        """
        CREATE TABLE IF NOT EXISTS documents (
            id TEXT PRIMARY KEY,
            org_id TEXT,
            uploaded_by TEXT,
            original_name TEXT NOT NULL,
            stored_name TEXT NOT NULL,
            ext TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            mime TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            pages_or_paras INTEGER,
            error TEXT,
            analysis_requested INTEGER NOT NULL DEFAULT 0,
            analysis_report TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    _migrate_documents()


def _migrate_documents():
    # staraya baza (bez org_id/uploaded_by) — dobavim kolonki na letu
    cols = [r["name"] for r in (_zapros("PRAGMA table_info(documents)", fetch="all") or [])]
    if "org_id" not in cols:
        _zapros("ALTER TABLE documents ADD COLUMN org_id TEXT")
    if "uploaded_by" not in cols:
        _zapros("ALTER TABLE documents ADD COLUMN uploaded_by TEXT")
    if "analysis_requested" not in cols:
        _zapros("ALTER TABLE documents ADD COLUMN analysis_requested INTEGER NOT NULL DEFAULT 0")
    if "analysis_report" not in cols:
        _zapros("ALTER TABLE documents ADD COLUMN analysis_report TEXT")


# ---------- polzovateli ----------
def create_user(user: dict):
    _zapros(
        "INSERT INTO users (id,email,password_hash,display_name,created_at) "
        "VALUES (:id,:email,:password_hash,:display_name,:created_at)",
        user,
    )


def get_user(user_id: str):
    row = _zapros("SELECT * FROM users WHERE id = ?", (user_id,), fetch="one")
    return dict(row) if row else None


def get_user_by_email(email: str):
    row = _zapros("SELECT * FROM users WHERE email = ?", (email.lower(),), fetch="one")
    return dict(row) if row else None


# ---------- organizacii ----------
def create_org(org: dict):
    _zapros(
        "INSERT INTO organizations (id,name,inn,created_by,created_at) "
        "VALUES (:id,:name,:inn,:created_by,:created_at)",
        org,
    )


def get_org(org_id: str):
    row = _zapros("SELECT * FROM organizations WHERE id = ?", (org_id,), fetch="one")
    return dict(row) if row else None


def list_user_orgs(user_id: str):
    rows = _zapros(
        """
        SELECT o.*, m.role AS role
        FROM organizations o
        JOIN memberships m ON m.org_id = o.id
        WHERE m.user_id = ?
        ORDER BY o.created_at DESC
        """,
        (user_id,),
        fetch="all",
    )
    return [dict(r) for r in rows]


# ---------- chlenstvo i roli ----------
def add_membership(user_id: str, org_id: str, role: str):
    _zapros(
        "INSERT OR REPLACE INTO memberships (user_id,org_id,role,created_at) VALUES (?,?,?,?)",
        (user_id, org_id, role, sejchas_utc()),
    )


def get_membership(user_id: str, org_id: str):
    row = _zapros(
        "SELECT * FROM memberships WHERE user_id = ? AND org_id = ?",
        (user_id, org_id),
        fetch="one",
    )
    return dict(row) if row else None


def list_members(org_id: str):
    rows = _zapros(
        """
        SELECT u.id AS user_id, u.email, u.display_name, m.role, m.created_at
        FROM memberships m
        JOIN users u ON u.id = m.user_id
        WHERE m.org_id = ?
        ORDER BY m.created_at
        """,
        (org_id,),
        fetch="all",
    )
    return [dict(r) for r in rows]


def update_member_role(user_id: str, org_id: str, role: str):
    _zapros(
        "UPDATE memberships SET role = ? WHERE user_id = ? AND org_id = ?",
        (role, user_id, org_id),
    )


def remove_member(user_id: str, org_id: str):
    _zapros("DELETE FROM memberships WHERE user_id = ? AND org_id = ?", (user_id, org_id))


def count_admins(org_id: str) -> int:
    return _zapros(
        "SELECT COUNT(*) FROM memberships WHERE org_id = ? AND role = 'admin'",
        (org_id,),
        fetch="scalar",
    ) or 0


# ---------- sessii ----------
def create_session(token_hash: str, user_id: str, expires_at: str):
    _zapros(
        "INSERT INTO sessions (token_hash,user_id,created_at,expires_at) VALUES (?,?,?,?)",
        (token_hash, user_id, sejchas_utc(), expires_at),
    )


def get_session(token_hash: str):
    row = _zapros("SELECT * FROM sessions WHERE token_hash = ?", (token_hash,), fetch="one")
    return dict(row) if row else None


def delete_session(token_hash: str):
    _zapros("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))


def delete_expired_sessions():
    _zapros("DELETE FROM sessions WHERE expires_at < ?", (sejchas_utc(),))


# ---------- dokumenty ----------
def insert_doc(doc: dict):
    _zapros(
        """
        INSERT INTO documents
            (id, org_id, uploaded_by, original_name, stored_name, ext, size_bytes,
             mime, status, pages_or_paras, error, analysis_requested, created_at)
        VALUES
            (:id, :org_id, :uploaded_by, :original_name, :stored_name, :ext, :size_bytes,
             :mime, :status, :pages_or_paras, :error, :analysis_requested, :created_at)
        """,
        {"analysis_requested": False, **doc},
    )


def get_doc(doc_id: str):
    row = _zapros("SELECT * FROM documents WHERE id = ?", (doc_id,), fetch="one")
    return dict(row) if row else None


def list_docs(org_id: str):
    rows = _zapros(
        """
        SELECT id, org_id, uploaded_by, original_name, stored_name, ext, size_bytes, mime,
               status, pages_or_paras, error, analysis_requested, created_at
        FROM documents WHERE org_id = ? ORDER BY created_at DESC
        """,
        (org_id,),
        fetch="all",
    )
    return [dict(r) for r in rows]


def set_status(doc_id: str, status: str, error: str | None = None):
    row = _zapros(
        """
        UPDATE documents SET status = ?, error = ?
        WHERE id = ? AND analysis_requested = 0 RETURNING *
        """,
        (status, error, doc_id),
        fetch="one",
    )
    return dict(row) if row else None


def queue_analysis(doc_id: str):
    row = _zapros(
        """
        UPDATE documents
        SET status = 'pending', analysis_requested = 1, error = NULL, analysis_report = NULL
        WHERE id = ? AND (analysis_requested = 0 OR status IN ('failed', 'ready')) RETURNING *
        """,
        (doc_id,),
        fetch="one",
    )
    return dict(row) if row else None


def claim_analysis(doc_id: str):
    row = _zapros(
        """
        UPDATE documents SET status = 'processing'
        WHERE id = ? AND analysis_requested = 1 AND status = 'pending' RETURNING *
        """,
        (doc_id,),
        fetch="one",
    )
    return dict(row) if row else None


def finish_analysis(doc_id: str, *, report: str | None = None, error: str | None = None):
    _zapros(
        """
        UPDATE documents SET status = ?, analysis_report = ?, error = ?
        WHERE id = ? AND analysis_requested = 1 AND status = 'processing'
        """,
        ("ready" if report is not None else "failed", report, error, doc_id),
    )


def interrupt_analyses():
    _zapros(
        """
        UPDATE documents SET status = 'failed', error = ?
        WHERE analysis_requested = 1 AND status IN ('pending', 'processing')
        """,
        ("Сервер перезапустился во время проверки. Запустите анализ повторно.",),
    )


def delete_doc(doc_id: str):
    _zapros("DELETE FROM documents WHERE id = ?", (doc_id,))
