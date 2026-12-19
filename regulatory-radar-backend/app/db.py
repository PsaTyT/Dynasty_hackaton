# db.py — baza RegRadar: polzovateli, organizacii, chlenstvo, sessii, dokumenty
import hashlib
import json
import re
import sqlite3
import threading
import uuid
from collections.abc import Sequence
from contextlib import closing, contextmanager
from datetime import date, datetime, timezone

from .config import DATABASE_URL, DB_PATH

_lock = threading.Lock()

# PostgreSQL — opt-in cherez DATABASE_URL=postgresql://...; po umolchaniyu SQLite.
USE_POSTGRES = DATABASE_URL.startswith(("postgresql://", "postgres://"))
if USE_POSTGRES:
    import psycopg
    from psycopg.rows import dict_row

    LIKE = "ILIKE"  # v PostgreSQL LIKE registrozavisim
else:
    LIKE = "LIKE"

_ORIGINAL_DB_PATH = DB_PATH
_PG_SCHEMAS: set[str] = set()


def _pg_schema_for_path() -> str | None:
    """Testy podmenyayut DB_PATH na vremennyj. V PostgreSQL izoliruem ih otdelnoj shemoj."""
    if str(DB_PATH) == str(_ORIGINAL_DB_PATH):
        return None
    return "radar_" + hashlib.sha1(str(DB_PATH).encode("utf-8")).hexdigest()[:16]


def _pg_connect():
    """Soedinenie k PostgreSQL; dlya podmennogo DB_PATH — v otdelnuyu shemu."""
    schema = _pg_schema_for_path()
    if schema is None:
        return psycopg.connect(DATABASE_URL, row_factory=dict_row)
    if schema not in _PG_SCHEMAS:
        with psycopg.connect(DATABASE_URL) as admin:
            admin.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
            admin.commit()
        _PG_SCHEMAS.add(schema)
    return psycopg.connect(
        DATABASE_URL, row_factory=dict_row, options=f"-c search_path={schema}"
    )


def sejchas_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def _pg_sql(sql: str, params) -> str:
    """Perevodit ? / :name v %s / %(name)s dlya psycopg."""
    if isinstance(params, dict):
        return re.sub(r":([a-zA-Z_][a-zA-Z0-9_]*)", r"%(\1)s", sql)
    return sql.replace("?", "%s")


def _pg_params(params):
    """V PostgreSQL INTEGER-kolonki ne prinimayut Python bool: normalizuem v 0/1."""
    if isinstance(params, dict):
        return {k: int(v) if isinstance(v, bool) else v for k, v in params.items()}
    return params


def _zapros(sql, params=(), fetch=None):
    """Uni-versalnyj zapros (SQLite ili PostgreSQL). fetch: one|all|scalar|None."""
    with _lock:
        if USE_POSTGRES:
            conn = _pg_connect()
            try:
                cur = conn.execute(_pg_sql(sql, params), _pg_params(params))
                if fetch == "one":
                    res = cur.fetchone()
                elif fetch == "all":
                    res = cur.fetchall()
                elif fetch == "scalar":
                    row = cur.fetchone()
                    if row is None:
                        res = None
                    elif isinstance(row, dict):
                        res = next(iter(row.values()), None)
                    else:
                        res = row[0]
                else:
                    res = None
                conn.commit()
                return res
            finally:
                conn.close()

        conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.create_function("casefold", 1, lambda value: (value or "").casefold())
        try:
            conn.execute("PRAGMA busy_timeout = 5000")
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


class _PgTx:
    """Mini-adapter: date sqlite-like execute/executemany poverh psycopg-soedineniya."""

    def __init__(self, conn):
        self.conn = conn

    def execute(self, sql, params=()):
        return self.conn.execute(_pg_sql(sql, params), _pg_params(params))

    def executemany(self, sql, seq):
        seq = list(seq)
        if not seq:
            return None
        if isinstance(seq[0], dict):
            seq = [_pg_params(item) for item in seq]
        cur = self.conn.cursor()
        cur.executemany(_pg_sql(sql, seq[0]), seq)
        return cur


@contextmanager
def _tranzakciya():
    """Odnа tranzakciya dlya SQLite ili PostgreSQL (vmesto pryamogo sqlite3.connect)."""
    with _lock:
        if USE_POSTGRES:
            conn = _pg_connect()
            try:
                yield _PgTx(conn)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
            return

        conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def init_db():
    # WAL — chtenie ne blokiruet zapis (tolko SQLite)
    if not USE_POSTGRES:
        _zapros("PRAGMA journal_mode = WAL")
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
            access_level TEXT NOT NULL DEFAULT 'org',
            created_at TEXT NOT NULL
        )
        """
    )
    _migrate_documents()
    _migrate_orgs()
    _init_extra_tables()
    _migrate_users()
    _migrate_requirements()
    _migrate_sources()
    _migrate_roles_to_5()


def _migrate_roles_to_5():
    """Staraya 4-rolnaya model -> 5 rolej iz TZ.

    admin sozdatel -> OWNER, ostalnye admin -> ORG_ADMIN,
    analyst -> COMPLIANCE_MANAGER, manager -> EMPLOYEE, viewer -> VIEWER.
    Idempotentno: povtornyj zapusk nichego ne menyaet.
    """
    _zapros(
        """
        UPDATE memberships SET role = 'OWNER'
        WHERE role = 'admin'
          AND user_id = (
              SELECT created_by FROM organizations WHERE organizations.id = memberships.org_id
          )
        """
    )
    _zapros("UPDATE memberships SET role = 'ORG_ADMIN' WHERE role = 'admin'")
    _zapros("UPDATE memberships SET role = 'COMPLIANCE_MANAGER' WHERE role = 'analyst'")
    _zapros("UPDATE memberships SET role = 'EMPLOYEE' WHERE role = 'manager'")
    _zapros("UPDATE memberships SET role = 'VIEWER' WHERE role = 'viewer'")


def _kolonki_tablicy(table: str) -> list[str]:
    """Spisok kolonok tablicy — rabotaet i v SQLite, i v PostgreSQL."""
    if USE_POSTGRES:
        rows = _zapros(
            "SELECT column_name AS name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = ?",
            (table,),
            fetch="all",
        )
    else:
        rows = _zapros(f"PRAGMA table_info({table})", fetch="all")
    return [r["name"] for r in (rows or [])]


def _migrate_orgs():
    # novye polya organizacii dobavlyaem na letu
    cols = _kolonki_tablicy("organizations")
    for c in ("country", "industry", "site", "contact_email"):
        if c not in cols:
            _zapros(f"ALTER TABLE organizations ADD COLUMN {c} TEXT")


def _migrate_users():
    cols = _kolonki_tablicy("users")
    if "email_verified" not in cols:
        _zapros("ALTER TABLE users ADD COLUMN email_verified INTEGER NOT NULL DEFAULT 0")
    if "position" not in cols:
        _zapros("ALTER TABLE users ADD COLUMN position TEXT")
    if "notification_settings" not in cols:
        _zapros("ALTER TABLE users ADD COLUMN notification_settings TEXT")
    if "active_org_id" not in cols:
        _zapros("ALTER TABLE users ADD COLUMN active_org_id TEXT")


def _migrate_requirements():
    cols = _kolonki_tablicy("requirements")
    if "source_id" not in cols:
        _zapros("ALTER TABLE requirements ADD COLUMN source_id TEXT")
    if "external_id" not in cols:
        _zapros("ALTER TABLE requirements ADD COLUMN external_id TEXT")


def _migrate_sources():
    cols = _kolonki_tablicy("sources")
    if cols and "fail_count" not in cols:
        _zapros("ALTER TABLE sources ADD COLUMN fail_count INTEGER NOT NULL DEFAULT 0")


def _init_extra_tables():
    _zapros(
        """
        CREATE TABLE IF NOT EXISTS requirements (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            text TEXT,
            source_name TEXT,
            source_url TEXT,
            category TEXT,
            applicability TEXT,
            published_at TEXT,
            effective_at TEXT,
            status TEXT NOT NULL DEFAULT 'new',
            created_by TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT
        )
        """
    )
    _zapros(
        """
        CREATE TABLE IF NOT EXISTS tasks (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT,
            requirement_id TEXT,
            analysis_id TEXT,
            assignee_id TEXT,
            created_by TEXT,
            due_date TEXT,
            priority TEXT NOT NULL DEFAULT 'medium',
            status TEXT NOT NULL DEFAULT 'new',
            created_at TEXT NOT NULL,
            updated_at TEXT
        )
        """
    )
    _zapros(
        """
        CREATE TABLE IF NOT EXISTS audit_log (
            id TEXT PRIMARY KEY,
            org_id TEXT,
            user_id TEXT,
            action TEXT NOT NULL,
            entity_type TEXT,
            entity_id TEXT,
            meta TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    _zapros(
        """
        CREATE TABLE IF NOT EXISTS invitations (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            email TEXT NOT NULL,
            role TEXT NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            invited_by TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL,
            accepted_at TEXT
        )
        """
    )
    _zapros(
        """
        CREATE TABLE IF NOT EXISTS notifications (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            org_id TEXT,
            title TEXT NOT NULL,
            message TEXT,
            kind TEXT,
            is_read INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """
    )
    _zapros(
        """
        CREATE TABLE IF NOT EXISTS document_access (
            document_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            granted_by TEXT,
            created_at TEXT NOT NULL,
            PRIMARY KEY (document_id, user_id)
        )
        """
    )
    _zapros(
        """
        CREATE TABLE IF NOT EXISTS sources (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            name TEXT NOT NULL,
            url TEXT NOT NULL,
            category TEXT,
            applicability TEXT,
            interval_hours INTEGER NOT NULL DEFAULT 24,
            is_active INTEGER NOT NULL DEFAULT 1,
            last_checked_at TEXT,
            last_status TEXT,
            last_error TEXT,
            fail_count INTEGER NOT NULL DEFAULT 0,
            created_by TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    _zapros(
        """
        CREATE TABLE IF NOT EXISTS auth_tokens (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            purpose TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            used_at TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    _zapros("""
        CREATE TABLE IF NOT EXISTS review_publication_impacts (
            snapshot_id TEXT NOT NULL,
            doc_id TEXT NOT NULL,
            findings TEXT,
            retry_at TEXT,
            PRIMARY KEY (snapshot_id, doc_id)
        )
    """)
    _zapros("CREATE INDEX IF NOT EXISTS review_impact_by_doc ON review_publication_impacts(doc_id)")


def _migrate_documents():
    # staraya baza (bez org_id/uploaded_by) — dobavim kolonki na letu
    cols = _kolonki_tablicy("documents")
    if "org_id" not in cols:
        _zapros("ALTER TABLE documents ADD COLUMN org_id TEXT")
    if "uploaded_by" not in cols:
        _zapros("ALTER TABLE documents ADD COLUMN uploaded_by TEXT")
    if "analysis_requested" not in cols:
        _zapros("ALTER TABLE documents ADD COLUMN analysis_requested INTEGER NOT NULL DEFAULT 0")
    if "analysis_report" not in cols:
        _zapros("ALTER TABLE documents ADD COLUMN analysis_report TEXT")
    if "access_level" not in cols:
        _zapros("ALTER TABLE documents ADD COLUMN access_level TEXT NOT NULL DEFAULT 'org'")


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


def update_display_name(user_id: str, name: str):
    _zapros("UPDATE users SET display_name = ? WHERE id = ?", (name, user_id))


def update_user_profile(user_id: str, fields: dict):
    allowed = {"display_name", "position"}
    _update_fields("users", "id", user_id, fields, allowed)


def update_email(user_id: str, email: str):
    _zapros("UPDATE users SET email = ?, email_verified = 0 WHERE id = ?", (email, user_id))


def set_active_org(user_id: str, org_id: str):
    _zapros("UPDATE users SET active_org_id = ? WHERE id = ?", (org_id, user_id))


NOTIFY_KEYS = ("tasks", "analysis", "monitoring", "membership")
NOTIFY_KIND_MAP = {
    "task_assigned": "tasks",
    "analysis_ready": "analysis",
    "analysis_failed": "analysis",
    "monitoring_new": "monitoring",
    "member_added": "membership",
    "member_role": "membership",
    "member_removed": "membership",
    "invitation_accepted": "membership",
}


def get_notification_settings(user_id: str) -> dict:
    prefs = {k: True for k in NOTIFY_KEYS}
    row = _zapros("SELECT notification_settings FROM users WHERE id = ?", (user_id,), fetch="one")
    if row and row["notification_settings"]:
        try:
            saved = json.loads(row["notification_settings"])
            for k in NOTIFY_KEYS:
                if k in saved:
                    prefs[k] = bool(saved[k])
        except Exception:
            pass
    return prefs


def set_notification_settings(user_id: str, settings: dict):
    _zapros(
        "UPDATE users SET notification_settings = ? WHERE id = ?",
        (json.dumps(settings, ensure_ascii=False), user_id),
    )


def update_password(user_id: str, password_hash: str):
    _zapros("UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, user_id))


def mark_email_verified(user_id: str):
    _zapros("UPDATE users SET email_verified = 1 WHERE id = ?", (user_id,))


def delete_user_sessions(user_id: str):
    _zapros("DELETE FROM sessions WHERE user_id = ?", (user_id,))


def create_auth_token(token: dict):
    _zapros(
        "INSERT INTO auth_tokens (id,user_id,token_hash,purpose,expires_at,created_at) "
        "VALUES (:id,:user_id,:token_hash,:purpose,:expires_at,:created_at)",
        token,
    )


def get_auth_token(token_hash: str, purpose: str):
    row = _zapros(
        "SELECT * FROM auth_tokens WHERE token_hash = ? AND purpose = ?",
        (token_hash, purpose),
        fetch="one",
    )
    return dict(row) if row else None


def mark_auth_token_used(token_id: str, used_at: str):
    _zapros("UPDATE auth_tokens SET used_at = ? WHERE id = ?", (used_at, token_id))


def delete_auth_tokens(user_id: str, purpose: str):
    _zapros("DELETE FROM auth_tokens WHERE user_id = ? AND purpose = ?", (user_id, purpose))


# ---------- organizacii ----------
def create_org(org: dict):
    _zapros(
        "INSERT INTO organizations (id,name,inn,country,industry,site,contact_email,created_by,created_at) "
        "VALUES (:id,:name,:inn,:country,:industry,:site,:contact_email,:created_by,:created_at)",
        {"inn": None, "country": None, "industry": None, "site": None, "contact_email": None, **org},
    )


def update_org(org_id: str, fields: dict):
    allowed = {"name", "inn", "country", "industry", "site", "contact_email"}
    _update_fields("organizations", "id", org_id, fields, allowed)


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
        "INSERT INTO memberships (user_id,org_id,role,created_at) VALUES (?,?,?,?) "
        "ON CONFLICT (user_id, org_id) DO UPDATE SET "
        "role = excluded.role, created_at = excluded.created_at",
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
        SELECT u.id AS user_id, u.email, u.display_name, u.position, m.role, m.created_at,
               (SELECT COUNT(*) FROM documents d
                 WHERE d.org_id = m.org_id AND d.uploaded_by = m.user_id) AS documents_count,
               (SELECT COUNT(*) FROM tasks t
                 WHERE t.org_id = m.org_id AND t.assignee_id = m.user_id) AS tasks_count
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
    # esli eto byla aktivnaya organizaciya polzovatelya — sbrosim
    _zapros(
        "UPDATE users SET active_org_id = NULL WHERE id = ? AND active_org_id = ?",
        (user_id, org_id),
    )


def count_owners(org_id: str) -> int:
    return _zapros(
        "SELECT COUNT(*) FROM memberships WHERE org_id = ? AND role = 'OWNER'",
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


def cleanup_expired():
    """Udalyaem prosrochennye sessii/tokeny, pomeshaem priglasheniya kak expired."""
    now = sejchas_utc()
    _zapros("DELETE FROM sessions WHERE expires_at < ?", (now,))
    _zapros("DELETE FROM auth_tokens WHERE expires_at < ? OR used_at IS NOT NULL", (now,))
    _zapros(
        "UPDATE invitations SET status = 'expired' WHERE status = 'pending' AND expires_at < ?",
        (now,),
    )


def ping() -> bool:
    return bool(_zapros("SELECT 1 AS x", fetch="scalar"))


def list_sessions(user_id: str):
    rows = _zapros(
        "SELECT created_at, expires_at, token_hash FROM sessions WHERE user_id = ? "
        "ORDER BY created_at DESC",
        (user_id,),
        fetch="all",
    )
    return [dict(r) for r in (rows or [])]


def delete_other_sessions(user_id: str, keep_token_hash: str):
    _zapros(
        "DELETE FROM sessions WHERE user_id = ? AND token_hash != ?",
        (user_id, keep_token_hash),
    )


# ---------- dokumenty ----------
def insert_doc(doc: dict):
    params = {"analysis_requested": 0, **doc}
    # v PostgreSQL INTEGER-kolonka ne prinimaet Python bool
    params["analysis_requested"] = int(bool(params.get("analysis_requested")))
    _zapros(
        """
        INSERT INTO documents
            (id, org_id, uploaded_by, original_name, stored_name, ext, size_bytes,
             mime, status, pages_or_paras, error, analysis_requested, created_at)
        VALUES
            (:id, :org_id, :uploaded_by, :original_name, :stored_name, :ext, :size_bytes,
             :mime, :status, :pages_or_paras, :error, :analysis_requested, :created_at)
        """,
        params,
    )


def get_doc(doc_id: str):
    row = _zapros("SELECT * FROM documents WHERE id = ?", (doc_id,), fetch="one")
    return dict(row) if row else None


def list_docs(org_id: str, status=None, limit=None, offset=0, q=None, ext=None, uploaded_by=None):
    sql = """
        SELECT id, org_id, uploaded_by, original_name, stored_name, ext, size_bytes, mime,
               status, pages_or_paras, error, analysis_requested, access_level, created_at
        FROM documents WHERE org_id = ?
    """
    params = [org_id]
    if status:
        sql += " AND status = ?"
        params.append(status)
    python_q = q.casefold() if (q and USE_POSTGRES) else None
    if q and not USE_POSTGRES:
        sql += f" AND original_name {LIKE} ?"
        params.append(f"%{q}%")
    if ext:
        sql += " AND ext = ?"
        params.append(ext.lower().lstrip("."))
    if uploaded_by:
        sql += " AND uploaded_by = ?"
        params.append(uploaded_by)
    sql += " ORDER BY created_at DESC"
    if limit is not None and python_q is None:
        sql += " LIMIT ? OFFSET ?"
        params += [limit, offset]
    rows = _zapros(sql, tuple(params), fetch="all")
    result = [dict(r) for r in (rows or [])]
    if python_q is not None:
        result = [r for r in result if python_q in (r.get("original_name") or "").casefold()]
        if limit is not None:
            result = result[offset : offset + limit]
    return result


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
    doc = get_doc(doc_id)
    _zapros(
        """
        UPDATE documents SET status = ?, analysis_report = ?, error = ?
        WHERE id = ? AND analysis_requested = 1 AND status = 'processing'
        """,
        ("ready" if report is not None else "failed", report, error, doc_id),
    )
    # uvedomim avtora zagruzki o rezultate analiza
    if doc and doc.get("uploaded_by") and doc.get("analysis_requested") and doc.get("status") == "processing":
        if report is not None:
            add_notification(
                doc["uploaded_by"],
                doc.get("org_id"),
                "Анализ документа готов",
                doc.get("original_name") or doc_id,
                "analysis_ready",
            )
        else:
            add_notification(
                doc["uploaded_by"],
                doc.get("org_id"),
                "Ошибка анализа документа",
                (doc.get("original_name") or doc_id) + (f": {error}" if error else ""),
                "analysis_failed",
            )


def replace_ready_report(doc_id: str, previous: str, report: str) -> bool:
    return bool(_zapros(
        """
        UPDATE documents SET analysis_report = ?
        WHERE id = ? AND status = 'ready' AND analysis_report = ? RETURNING id
        """,
        (report, doc_id, previous),
        fetch="scalar",
    ))


def create_norm_catalog() -> None:
    _zapros("""
        CREATE TABLE IF NOT EXISTS review_norm_catalog (
            id TEXT PRIMARY KEY, profile TEXT NOT NULL, reference TEXT NOT NULL,
            source_url TEXT NOT NULL, requirement TEXT NOT NULL, candidate_pattern TEXT NOT NULL,
            local_rule TEXT, requires_evidence INTEGER NOT NULL DEFAULT 0
        )
    """)
    _zapros("""
        CREATE TABLE IF NOT EXISTS review_act_snapshots (
            id TEXT PRIMARY KEY, publication_id TEXT NOT NULL, published_on TEXT NOT NULL,
            effective_on TEXT, fetched_at TEXT NOT NULL, state TEXT NOT NULL, body TEXT,
            source_url TEXT NOT NULL, title TEXT NOT NULL
        )
    """)
    _zapros("""
        CREATE INDEX IF NOT EXISTS review_act_by_publication
        ON review_act_snapshots(publication_id, fetched_at)
    """)
    _zapros("""
        CREATE TABLE IF NOT EXISTS review_norm_editions (
            norm_id TEXT NOT NULL, snapshot_id TEXT NOT NULL, requirement TEXT NOT NULL, reference TEXT, source_url TEXT,
            effective_on TEXT,
            PRIMARY KEY (norm_id, snapshot_id)
        )
    """)
    edition_columns = set(_kolonki_tablicy("review_norm_editions"))
    if "reference" not in edition_columns:
        _zapros("ALTER TABLE review_norm_editions ADD COLUMN reference TEXT")
    if "source_url" not in edition_columns:
        _zapros("ALTER TABLE review_norm_editions ADD COLUMN source_url TEXT")
    if "effective_on" not in edition_columns:
        _zapros("ALTER TABLE review_norm_editions ADD COLUMN effective_on TEXT")
    _zapros("""
        CREATE TABLE IF NOT EXISTS review_rechecks (
            doc_id TEXT NOT NULL, norm_id TEXT NOT NULL, edition_id TEXT NOT NULL,
            state TEXT NOT NULL, retry_at TEXT NOT NULL, lease TEXT NOT NULL,
            PRIMARY KEY (doc_id, norm_id, edition_id)
        )
    """)


def register_review_norm(record: dict) -> None:
    _zapros("""
        INSERT INTO review_norm_catalog (
            id, profile, reference, source_url, requirement, candidate_pattern, local_rule, requires_evidence
        ) VALUES (
            :id, :profile, :reference, :source_url, :requirement, :candidate_pattern, :local_rule, :requires_evidence
        )
        ON CONFLICT(id) DO NOTHING
    """, record)


def list_review_norms(profile: str | None = None, *, as_of: str | None = None) -> list[dict]:
    date_limit = as_of or date.today().isoformat()
    rows = _zapros("""
        SELECT n.*, e.requirement AS edition_text, e.reference AS edition_reference,
               COALESCE(e.effective_on, a.effective_on) AS effective_on, a.id AS edition_id,
               COALESCE(e.source_url, a.source_url) AS edition_url, a.title AS edition_title
        FROM review_norm_catalog n
        LEFT JOIN review_norm_editions e ON e.norm_id = n.id AND e.snapshot_id = (
            SELECT e2.snapshot_id FROM review_norm_editions e2
            JOIN review_act_snapshots a2 ON a2.id = e2.snapshot_id
            WHERE e2.norm_id = n.id AND COALESCE(e2.effective_on, a2.effective_on) <= :day AND a2.published_on <= :day
              AND NOT EXISTS (
                SELECT 1 FROM review_act_snapshots newer
                WHERE newer.publication_id = a2.publication_id AND newer.body IS NOT NULL
                  AND (newer.effective_on <= :day OR EXISTS (
                    SELECT 1 FROM review_norm_editions ne WHERE ne.snapshot_id = newer.id
                      AND ne.norm_id = e2.norm_id AND ne.effective_on <= :day
                  ))
                  AND (newer.fetched_at, newer.id) > (a2.fetched_at, a2.id)
              )
            ORDER BY COALESCE(e2.effective_on, a2.effective_on) DESC,
                     a2.published_on DESC, a2.fetched_at DESC, a2.id DESC
            LIMIT 1
        )
        LEFT JOIN review_act_snapshots a ON a.id = e.snapshot_id
        WHERE CAST(:profile AS TEXT) IS NULL OR n.profile = :profile
        ORDER BY n.id
    """, {"day": date_limit, "profile": profile}, fetch="all")
    return [dict(row) for row in rows]


def pending_official_texts(source_ids: tuple[str, ...], earliest: str, retry_before: str, limit: int):
    names = ",".join("?" for _ in source_ids)
    rows = _zapros(f"""
        SELECT r.* FROM requirements r
        WHERE r.source_id IN ({names}) AND r.published_at >= ?
        AND NOT EXISTS (
            SELECT 1 FROM review_act_snapshots a
            WHERE a.publication_id = r.id AND a.fetched_at >= ?
        )
        ORDER BY r.published_at DESC, r.id LIMIT ?
    """, (*source_ids, earliest, retry_before, limit), fetch="all")
    return [dict(row) for row in rows]


def edition_source_links(edition_ids: Sequence[str]) -> dict[tuple[str, str], str]:
    if not edition_ids:
        return {}
    ids = list(set(edition_ids))
    placeholders = ", ".join("?" for _ in ids)
    rows = _zapros(f"""
        SELECT snapshot_id, norm_id, source_url FROM review_norm_editions
        WHERE source_url IS NOT NULL AND snapshot_id IN ({placeholders})
    """, tuple(ids), fetch="all")
    return {(row["snapshot_id"], row["norm_id"]): row["source_url"] for row in rows}


def publication_impact_snapshot(publication_id: str):
    return _zapros("""
        SELECT a.*, r.source_id FROM review_act_snapshots a
        JOIN requirements r ON r.id = a.publication_id
        WHERE a.publication_id = ?
        ORDER BY (a.body IS NOT NULL) DESC, a.fetched_at DESC, a.id DESC LIMIT 1
    """, (publication_id,), fetch="one")


def pending_publication_impacts(source_ids: Sequence[str], earliest: str, now: str, limit: int):
    if not source_ids:
        return []
    placeholders = ", ".join("?" for _ in source_ids)
    return _zapros(f"""
        WITH recent AS (
            SELECT r.id, r.published_at, (
                SELECT a.id FROM review_act_snapshots a
                WHERE a.publication_id = r.id AND a.body IS NOT NULL
                ORDER BY a.fetched_at DESC, a.id DESC LIMIT 1
            ) AS snapshot_id
            FROM requirements r
            WHERE r.published_at >= ? AND r.source_id IN ({placeholders})
        )
        SELECT recent.id AS publication_id, recent.snapshot_id, d.*
        FROM recent CROSS JOIN documents d
        WHERE recent.snapshot_id IS NOT NULL AND d.org_id IS NOT NULL
          AND NOT EXISTS (
              SELECT 1 FROM review_publication_impacts i
              WHERE i.snapshot_id = recent.snapshot_id AND i.doc_id = d.id
                AND (i.retry_at IS NULL OR i.retry_at > ?)
          )
        ORDER BY recent.published_at DESC, recent.id, d.created_at, d.id LIMIT ?
    """, (earliest, *source_ids, now, limit), fetch="all")


def save_publication_impact(snapshot_id: str, doc_id: str, findings: str | None, retry_at: str | None = None):
    _zapros("""
        INSERT INTO review_publication_impacts(snapshot_id, doc_id, findings, retry_at)
        SELECT ?, id, ?, ? FROM documents WHERE id = ? AND org_id IS NOT NULL
        ON CONFLICT(snapshot_id, doc_id) DO UPDATE SET findings = excluded.findings, retry_at = excluded.retry_at
        WHERE review_publication_impacts.findings IS NULL
    """, (snapshot_id, findings, retry_at, doc_id))


def publication_impact_counts(snapshot_id: str, org_id: str):
    return _zapros("""
        SELECT COUNT(*) AS total_documents,
               COUNT(i.findings) AS checked_documents,
               COUNT(i.doc_id) - COUNT(i.findings) AS unreadable_documents,
               COUNT(CASE WHEN i.findings <> '[]' THEN 1 END) AS affected_documents
        FROM documents d
        LEFT JOIN review_publication_impacts i ON i.doc_id = d.id AND i.snapshot_id = ?
        WHERE d.org_id = ?
    """, (snapshot_id, org_id), fetch="one")


def publication_impact_matches(snapshot_id: str, org_id: str, limit: int, offset: int):
    return _zapros("""
        SELECT d.id, d.original_name, i.findings FROM review_publication_impacts i
        JOIN documents d ON d.id = i.doc_id
        WHERE i.snapshot_id = ? AND d.org_id = ? AND i.findings <> '[]'
        ORDER BY d.original_name, d.id LIMIT ? OFFSET ?
    """, (snapshot_id, org_id, limit, offset), fetch="all")


def save_official_snapshot(
    snapshot: dict, editions: dict[str, str], *, catalog: Sequence[dict] = (), summary: str | None = None,
    links: dict[str, str] | None = None, effective_dates: dict[str, str] | None = None,
) -> None:
    with _tranzakciya() as conn:
        conn.executemany("""
            INSERT INTO review_norm_catalog
                (id, profile, reference, source_url, requirement, candidate_pattern, local_rule, requires_evidence)
            VALUES (:id, :profile, :reference, :source_url, :requirement, :candidate_pattern, :local_rule, :requires_evidence)
            ON CONFLICT(id) DO NOTHING
        """, catalog)
        conn.execute("""
            INSERT INTO review_act_snapshots
                (id, publication_id, published_on, effective_on, fetched_at, state, body, source_url, title)
            VALUES (:id, :publication_id, :published_on, :effective_on, :fetched_at, :state, :body, :source_url, :title)
            ON CONFLICT(id) DO UPDATE SET fetched_at = excluded.fetched_at, state = excluded.state,
                                         effective_on = excluded.effective_on, source_url = excluded.source_url
        """, snapshot)
        conn.execute("DELETE FROM review_norm_editions WHERE snapshot_id = ?", (snapshot["id"],))
        references = {row["id"]: row["reference"] for row in catalog}
        conn.executemany("""
            INSERT INTO review_norm_editions(norm_id, snapshot_id, requirement, reference, source_url, effective_on)
            VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING
        """, [(norm_id, snapshot["id"], text, references.get(norm_id), (links or {}).get(norm_id),
               (effective_dates or {}).get(norm_id))
              for norm_id, text in editions.items()])
        if snapshot["body"] is not None:
            conn.execute("UPDATE requirements SET effective_at = ?, text = COALESCE(?, text) WHERE id = ?",
                         (snapshot["effective_on"], summary, snapshot["publication_id"]))


def pending_edition_documents(
    norm_id: str, edition_id: str, now: str, limit: int, *, use_model: bool = False,
) -> list[dict]:
    if USE_POSTGRES:
        historical = (
            "OR (j.state = 'historical' AND CASE WHEN pg_input_is_valid(d.analysis_report, 'jsonb') "
            "THEN COALESCE(d.analysis_report::jsonb #>> '{auto_norm_selection,pinned_date}', 'false') "
            "NOT IN ('true', '1') ELSE FALSE END)"
        )
    else:
        historical = (
            "OR (j.state = 'historical' AND CASE WHEN json_valid(d.analysis_report) "
            "THEN COALESCE(json_extract(d.analysis_report, '$.auto_norm_selection.pinned_date'), 0) = 0 "
            "ELSE 0 END)"
        )
    rows = _zapros(f"""
        SELECT d.* FROM documents d
        LEFT JOIN review_rechecks j ON j.doc_id = d.id AND j.norm_id = ? AND j.edition_id = ?
        WHERE d.status = 'ready' AND d.org_id IS NOT NULL
          AND d.analysis_requested = 1 AND d.analysis_report IS NOT NULL
          AND (j.doc_id IS NULL OR (j.state IN ('running', 'retry') AND j.retry_at <= ?)
               OR (? AND j.state IN ('reviewed', 'current'))
               {historical})
        ORDER BY d.created_at, d.id LIMIT ?
    """, (norm_id, edition_id, now, use_model, limit), fetch="all")
    return [dict(row) for row in rows]


def claim_edition_recheck(
    key: tuple[str, str, str], now: str, retry_at: str, *, use_model: bool = False,
) -> str | None:
    lease = uuid.uuid4().hex
    return _zapros("""
        INSERT INTO review_rechecks (doc_id, norm_id, edition_id, state, retry_at, lease)
        VALUES (?, ?, ?, 'running', ?, ?)
        ON CONFLICT(doc_id, norm_id, edition_id) DO UPDATE SET
            state = 'running', retry_at = excluded.retry_at, lease = excluded.lease
        WHERE (review_rechecks.state IN ('running', 'retry') AND review_rechecks.retry_at <= ?)
           OR review_rechecks.state = 'historical'
           OR (? AND review_rechecks.state IN ('reviewed', 'current'))
        RETURNING lease
    """, (*key, retry_at, lease, now, use_model), fetch="scalar")


def finish_edition_recheck(
    key: tuple[str, str, str], lease: str, state: str, *, previous: str | None = None, report: str | None = None,
) -> bool:
    with _tranzakciya() as conn:
        cursor = conn.execute("""
            UPDATE review_rechecks SET state = ?
            WHERE doc_id = ? AND norm_id = ? AND edition_id = ? AND lease = ? AND state = 'running'
        """, (state, *key, lease))
        if not cursor.rowcount:
            return False
        if report is not None:
            cursor = conn.execute("""
                UPDATE documents SET analysis_report = ?
                WHERE id = ? AND status = 'ready' AND analysis_report = ?
            """, (report, key[0], previous))
            if not cursor.rowcount:
                conn.execute("""
                    UPDATE review_rechecks SET state = 'retry'
                    WHERE doc_id = ? AND norm_id = ? AND edition_id = ? AND lease = ?
                """, (*key, lease))
                return False
        return True


def interrupt_analyses():
    _zapros(
        """
        UPDATE documents SET status = 'failed', error = ?
        WHERE analysis_requested = 1 AND status IN ('pending', 'processing')
        """,
        ("Сервер перезапустился во время проверки. Запустите анализ повторно.",),
    )


def delete_doc(doc_id: str):
    with _tranzakciya() as conn:
        conn.execute("DELETE FROM review_publication_impacts WHERE doc_id = ?", (doc_id,))
        conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))


def _update_fields(table: str, key_col: str, key_val, fields: dict, allowed: set):
    """Bezopasnyj UPDATE: tolko razreshennye kolonki i parametrizaciya."""
    pairs = {k: v for k, v in fields.items() if k in allowed}
    if not pairs:
        return
    sets = ", ".join(f"{k} = :{k}" for k in pairs)
    params = dict(pairs)
    params["_key"] = key_val
    _zapros(f"UPDATE {table} SET {sets} WHERE {key_col} = :_key", params)


# ---------- normativnye trebovaniya (monitoring) ----------
def create_requirement(req: dict, *, if_missing: bool = False):
    return _zapros(
        """
        INSERT INTO requirements
            (id, title, text, source_name, source_url, category, applicability,
             published_at, effective_at, status, source_id, external_id,
             created_by, created_at, updated_at)
        VALUES
            (:id, :title, :text, :source_name, :source_url, :category, :applicability,
             :published_at, :effective_at, :status, :source_id, :external_id,
             :created_by, :created_at, :updated_at)
        """ + (" ON CONFLICT(id) DO NOTHING RETURNING id" if if_missing else ""),
        {"source_id": None, "external_id": None, **req},
        fetch="scalar" if if_missing else None,
    )


def get_requirement(req_id: str):
    row = _zapros("SELECT * FROM requirements WHERE id = ?", (req_id,), fetch="one")
    return dict(row) if row else None


def get_requirement_by_source(source_id: str, external_id: str):
    row = _zapros(
        "SELECT * FROM requirements WHERE source_id = ? AND external_id = ?",
        (source_id, external_id),
        fetch="one",
    )
    return dict(row) if row else None


def list_requirements(
    status=None,
    category=None,
    q=None,
    applicability=None,
    published_from=None,
    published_to=None,
    limit=None,
    offset=0,
    source_ids: tuple[str, ...] = (),
):
    sql = "SELECT * FROM requirements"
    where = []
    params = []
    if source_ids:
        placeholders = ", ".join("?" for _ in source_ids)
        where.append(f"source_id IN ({placeholders})")
        params.extend(source_ids)
    if status:
        where.append("status = ?")
        params.append(status)
    if category:
        where.append("category = ?")
        params.append(category)
    if applicability:
        where.append("applicability = ?")
        params.append(applicability)
    if q:
        if USE_POSTGRES:
            # V PostgreSQL s lokal'yu C ILIKE ne menyaet registr kirillicy —
            # fil'truem v Python (casefold) nizhe, posle SQL-vyborki.
            pass
        elif source_ids:
            # SQLite LIKE ne delit registr dlya kirillicy — ispolzuem casefold (funkciya zaregistrirovana v _zapros)
            where.append("(instr(casefold(title), ?) > 0 OR instr(casefold(text), ?) > 0)")
            params.extend([q.casefold(), q.casefold()])
        else:
            where.append(f"(title {LIKE} ? OR text {LIKE} ?)")
            params += [f"%{q}%", f"%{q}%"]
    if published_from:
        where.append("published_at >= ?")
        params.append(published_from)
    if published_to:
        where.append("published_at <= ?")
        params.append(published_to)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY published_at DESC, created_at DESC, id" if source_ids else " ORDER BY created_at DESC"
    python_q = q.casefold() if (q and USE_POSTGRES) else None
    if limit is not None and python_q is None:
        sql += " LIMIT ? OFFSET ?"
        params += [limit, offset]
    rows = _zapros(sql, tuple(params), fetch="all")
    result = [dict(r) for r in (rows or [])]
    if python_q is not None:
        result = [
            r
            for r in result
            if python_q in (r.get("title") or "").casefold()
            or python_q in (r.get("text") or "").casefold()
        ]
        if limit is not None:
            result = result[offset : offset + limit]
    return result


def update_requirement(req_id: str, fields: dict):
    allowed = {
        "title", "text", "source_name", "source_url", "category",
        "applicability", "published_at", "effective_at", "status", "updated_at",
    }
    _update_fields("requirements", "id", req_id, fields, allowed)


def delete_requirement(req_id: str):
    _zapros("DELETE FROM requirements WHERE id = ?", (req_id,))


# ---------- zadachi (plan dejstvij) ----------
def _task_select():
    return """
        SELECT t.*, u.email AS assignee_email, u.display_name AS assignee_name
        FROM tasks t
        LEFT JOIN users u ON u.id = t.assignee_id
    """


def create_task(task: dict):
    _zapros(
        """
        INSERT INTO tasks
            (id, org_id, title, description, requirement_id, analysis_id, assignee_id,
             created_by, due_date, priority, status, created_at, updated_at)
        VALUES
            (:id, :org_id, :title, :description, :requirement_id, :analysis_id, :assignee_id,
             :created_by, :due_date, :priority, :status, :created_at, :updated_at)
        """,
        {
            "description": None,
            "requirement_id": None,
            "analysis_id": None,
            "assignee_id": None,
            "due_date": None,
            "priority": "medium",
            "status": "new",
            **task,
        },
    )


def get_task(task_id: str):
    row = _zapros(_task_select() + " WHERE t.id = ?", (task_id,), fetch="one")
    return dict(row) if row else None


def list_tasks(org_id, status=None, assignee_id=None, limit=None, offset=0):
    sql = _task_select() + " WHERE t.org_id = ?"
    params = [org_id]
    if status:
        sql += " AND t.status = ?"
        params.append(status)
    if assignee_id:
        sql += " AND t.assignee_id = ?"
        params.append(assignee_id)
    sql += " ORDER BY t.created_at DESC"
    if limit is not None:
        sql += " LIMIT ? OFFSET ?"
        params += [limit, offset]
    rows = _zapros(sql, tuple(params), fetch="all")
    return [dict(r) for r in (rows or [])]


def update_task(task_id: str, fields: dict):
    allowed = {
        "title", "description", "requirement_id", "analysis_id", "assignee_id",
        "due_date", "priority", "status", "updated_at",
    }
    _update_fields("tasks", "id", task_id, fields, allowed)


def delete_task(task_id: str):
    _zapros("DELETE FROM tasks WHERE id = ?", (task_id,))


# ---------- audit ----------
def add_audit(org_id, user_id, action, entity_type=None, entity_id=None, meta=None):
    aid = uuid.uuid4().hex
    _zapros(
        "INSERT INTO audit_log (id,org_id,user_id,action,entity_type,entity_id,meta,created_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (
            aid,
            org_id,
            user_id,
            action,
            entity_type,
            entity_id,
            json.dumps(meta or {}, ensure_ascii=False),
            sejchas_utc(),
        ),
    )
    return aid


def list_audit(org_id, action=None, limit=50, offset=0):
    sql = "SELECT * FROM audit_log WHERE org_id = ?"
    params = [org_id]
    if action:
        sql += " AND action = ?"
        params.append(action)
    sql += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
    params += [limit, offset]
    rows = _zapros(sql, tuple(params), fetch="all") or []
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["meta"] = json.loads(d["meta"]) if d.get("meta") else None
        except Exception:
            d["meta"] = None
        out.append(d)
    return out


# ---------- priglasheniya ----------
def create_invitation(inv: dict):
    _zapros(
        """
        INSERT INTO invitations
            (id, org_id, email, role, token_hash, invited_by, status, expires_at, created_at)
        VALUES
            (:id, :org_id, :email, :role, :token_hash, :invited_by, :status, :expires_at, :created_at)
        """,
        inv,
    )


def get_invitation(inv_id: str):
    row = _zapros("SELECT * FROM invitations WHERE id = ?", (inv_id,), fetch="one")
    return dict(row) if row else None


def get_invitation_by_token_hash(token_hash: str):
    row = _zapros("SELECT * FROM invitations WHERE token_hash = ?", (token_hash,), fetch="one")
    return dict(row) if row else None


def list_invitations(org_id: str):
    rows = _zapros(
        "SELECT * FROM invitations WHERE org_id = ? ORDER BY created_at DESC",
        (org_id,),
        fetch="all",
    )
    return [dict(r) for r in (rows or [])]


def list_invitations_by_email(email: str):
    rows = _zapros(
        "SELECT * FROM invitations WHERE email = ? AND status = 'pending' ORDER BY created_at DESC",
        (email.lower(),),
        fetch="all",
    )
    return [dict(r) for r in (rows or [])]


def update_invitation_status(inv_id: str, status: str, accepted_at: str | None = None):
    _zapros(
        "UPDATE invitations SET status = ?, accepted_at = ? WHERE id = ?",
        (status, accepted_at, inv_id),
    )


def delete_invitation(inv_id: str):
    _zapros("DELETE FROM invitations WHERE id = ?", (inv_id,))


# ---------- uvedomleniya ----------
def add_notification(user_id: str, org_id, title: str, message=None, kind=None):
    # uchityvaem nastroyki polzovatelya po tipu uvedomleniya
    key = NOTIFY_KIND_MAP.get(kind or "")
    if key and not get_notification_settings(user_id).get(key, True):
        return None
    nid = uuid.uuid4().hex
    _zapros(
        "INSERT INTO notifications (id,user_id,org_id,title,message,kind,is_read,created_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (nid, user_id, org_id, title, message, kind, 0, sejchas_utc()),
    )
    return nid


def list_notifications(user_id: str, unread_only=False, limit=50, offset=0):
    sql = "SELECT * FROM notifications WHERE user_id = ?"
    params = [user_id]
    if unread_only:
        sql += " AND is_read = 0"
    sql += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
    params += [limit, offset]
    rows = _zapros(sql, tuple(params), fetch="all") or []
    out = []
    for r in rows:
        d = dict(r)
        d["is_read"] = bool(d.get("is_read"))
        out.append(d)
    return out


def get_notification(notif_id: str):
    row = _zapros("SELECT * FROM notifications WHERE id = ?", (notif_id,), fetch="one")
    if not row:
        return None
    d = dict(row)
    d["is_read"] = bool(d.get("is_read"))
    return d


def mark_notification_read(notif_id: str):
    _zapros("UPDATE notifications SET is_read = 1 WHERE id = ?", (notif_id,))


def mark_all_notifications_read(user_id: str):
    _zapros("UPDATE notifications SET is_read = 1 WHERE user_id = ? AND is_read = 0", (user_id,))


# ---------- otchety ----------
def count_by_status(table: str, org_id=None):
    if org_id is not None:
        rows = _zapros(
            f"SELECT status, COUNT(*) AS c FROM {table} WHERE org_id = ? GROUP BY status",
            (org_id,),
            fetch="all",
        )
    else:
        rows = _zapros(f"SELECT status, COUNT(*) AS c FROM {table} GROUP BY status", fetch="all")
    return {r["status"]: r["c"] for r in (rows or [])}


def list_docs_with_reports(org_id: str):
    rows = _zapros(
        "SELECT id, original_name, analysis_report FROM documents "
        "WHERE org_id = ? AND analysis_report IS NOT NULL",
        (org_id,),
        fetch="all",
    )
    return [dict(r) for r in (rows or [])]


def list_docs_for_report(org_id: str):
    rows = _zapros(
        "SELECT id, original_name, status, created_at, uploaded_by, analysis_requested, "
        "analysis_report, access_level FROM documents WHERE org_id = ? ORDER BY created_at DESC",
        (org_id,),
        fetch="all",
    )
    return [dict(r) for r in (rows or [])]


# ---------- dostup k dokumentam (ACL) ----------
def set_document_access_level(doc_id: str, level: str):
    _zapros("UPDATE documents SET access_level = ? WHERE id = ?", (level, doc_id))


def add_document_access(document_id: str, user_id: str, granted_by: str):
    _zapros(
        "INSERT INTO document_access (document_id,user_id,granted_by,created_at) "
        "VALUES (?,?,?,?) "
        "ON CONFLICT (document_id, user_id) DO UPDATE SET "
        "granted_by = excluded.granted_by, created_at = excluded.created_at",
        (document_id, user_id, granted_by, sejchas_utc()),
    )


def remove_document_access(document_id: str, user_id: str):
    _zapros(
        "DELETE FROM document_access WHERE document_id = ? AND user_id = ?",
        (document_id, user_id),
    )


def list_document_access(document_id: str):
    rows = _zapros(
        """
        SELECT a.user_id, u.email, u.display_name, a.created_at
        FROM document_access a
        JOIN users u ON u.id = a.user_id
        WHERE a.document_id = ?
        ORDER BY a.created_at
        """,
        (document_id,),
        fetch="all",
    )
    return [dict(r) for r in (rows or [])]


def has_document_access(document_id: str, user_id: str) -> bool:
    row = _zapros(
        "SELECT 1 AS x FROM document_access WHERE document_id = ? AND user_id = ?",
        (document_id, user_id),
        fetch="one",
    )
    return bool(row)


# ---------- istochniki monitoringa ----------
def create_source(source: dict, *, if_missing: bool = False):
    _zapros(
        """
        INSERT INTO sources
            (id, org_id, name, url, category, applicability, interval_hours,
             is_active, created_by, created_at)
        VALUES
            (:id, :org_id, :name, :url, :category, :applicability, :interval_hours,
             :is_active, :created_by, :created_at)
        """ + (" ON CONFLICT(id) DO NOTHING" if if_missing else ""),
        {
            "category": None,
            "applicability": None,
            "interval_hours": 24,
            "is_active": 1,
            **source,
        },
    )


def get_source(source_id: str):
    row = _zapros("SELECT * FROM sources WHERE id = ?", (source_id,), fetch="one")
    return dict(row) if row else None


def list_sources(org_id: str):
    rows = _zapros(
        "SELECT * FROM sources WHERE org_id = ? ORDER BY created_at DESC",
        (org_id,),
        fetch="all",
    )
    return [dict(r) for r in (rows or [])]


def update_source(source_id: str, fields: dict):
    allowed = {
        "name", "url", "category", "applicability", "interval_hours",
        "is_active", "last_checked_at", "last_status", "last_error",
    }
    _update_fields("sources", "id", source_id, fields, allowed)


def delete_source(source_id: str):
    _zapros("DELETE FROM sources WHERE id = ?", (source_id,))


def list_active_sources():
    rows = _zapros("SELECT * FROM sources WHERE is_active = 1", fetch="all")
    return [dict(r) for r in (rows or [])]


def mark_source_checked(source_id: str, status: str, error: str | None = None):
    if status == "ok":
        _zapros(
            "UPDATE sources SET last_checked_at = ?, last_status = ?, last_error = ?, "
            "fail_count = 0 WHERE id = ?",
            (sejchas_utc(), status, error, source_id),
        )
    else:
        _zapros(
            "UPDATE sources SET last_checked_at = ?, last_status = ?, last_error = ?, "
            "fail_count = COALESCE(fail_count, 0) + 1 WHERE id = ?",
            (sejchas_utc(), status, error, source_id),
        )
