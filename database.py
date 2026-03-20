"""
database.py — SQLite layer for DocGen v2.
Includes local cache of Google Sheet data for failsafe operation.
"""
import sqlite3
import json
import os
from pathlib import Path
from config import DB_PATH, UPLOAD_DIR, TEMPLATE_DIR, OUTPUT_DIR


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    Path(UPLOAD_DIR).mkdir(exist_ok=True)
    Path(TEMPLATE_DIR).mkdir(exist_ok=True)
    Path(OUTPUT_DIR).mkdir(exist_ok=True)

    with get_conn() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                username    TEXT UNIQUE NOT NULL,
                password    TEXT NOT NULL,
                role        TEXT NOT NULL DEFAULT 'user',
                created_at  TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS templates (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                template_name TEXT NOT NULL,
                file_path     TEXT NOT NULL,
                file_type     TEXT NOT NULL DEFAULT 'docx',
                config_json   TEXT DEFAULT '{}',
                created_at    TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS user_templates (
                user_id     INTEGER NOT NULL,
                template_id INTEGER NOT NULL,
                PRIMARY KEY (user_id, template_id),
                FOREIGN KEY (user_id)     REFERENCES users(id)     ON DELETE CASCADE,
                FOREIGN KEY (template_id) REFERENCES templates(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS excel_data (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                file_name   TEXT NOT NULL,
                file_path   TEXT NOT NULL,
                sheet_name  TEXT DEFAULT 'Sheet1',
                uploaded_at TEXT DEFAULT (datetime('now'))
            );

            -- Remote control cache from Google Sheet
            CREATE TABLE IF NOT EXISTS gsheet_cache (
                username             TEXT PRIMARY KEY,
                is_active            INTEGER DEFAULT 1,
                expiry_date          TEXT DEFAULT '',
                max_documents        INTEGER DEFAULT 100,
                documents_generated  INTEGER DEFAULT 0,
                synced_at            TEXT DEFAULT (datetime('now'))
            );

            -- Generation log
            CREATE TABLE IF NOT EXISTS gen_log (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                username    TEXT NOT NULL,
                template_id INTEGER,
                record_key  TEXT,
                pdf_path    TEXT,
                generated_at TEXT DEFAULT (datetime('now'))
            );

            -- Session revocation list
            CREATE TABLE IF NOT EXISTS revoked_sessions (
                username    TEXT PRIMARY KEY,
                revoked_at  TEXT DEFAULT (datetime('now'))
            );
        """)


# ─── Users ────────────────────────────────────────────────────────────────────
def create_user(username, hashed_pw, role="user"):
    with get_conn() as c:
        cur = c.execute("INSERT INTO users(username,password,role) VALUES(?,?,?)",
                        (username, hashed_pw, role))
        return cur.lastrowid

def get_user(username):
    with get_conn() as c:
        return c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()

def get_user_by_id(uid):
    with get_conn() as c:
        return c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()

def get_all_users():
    with get_conn() as c:
        return c.execute("SELECT id,username,role,created_at FROM users ORDER BY id").fetchall()

def delete_user(uid):
    with get_conn() as c:
        c.execute("DELETE FROM users WHERE id=?", (uid,))

def update_password(uid, hashed_pw):
    with get_conn() as c:
        c.execute("UPDATE users SET password=? WHERE id=?", (hashed_pw, uid))


# ─── Templates ────────────────────────────────────────────────────────────────
def create_template(name, file_path, file_type="docx", config=None):
    with get_conn() as c:
        cur = c.execute(
            "INSERT INTO templates(template_name,file_path,file_type,config_json) VALUES(?,?,?,?)",
            (name, file_path, file_type, json.dumps(config or {})))
        return cur.lastrowid

def get_all_templates():
    with get_conn() as c:
        return c.execute("SELECT * FROM templates ORDER BY id").fetchall()

def get_template(tid):
    with get_conn() as c:
        return c.execute("SELECT * FROM templates WHERE id=?", (tid,)).fetchone()

def update_template_config(tid, config):
    with get_conn() as c:
        c.execute("UPDATE templates SET config_json=? WHERE id=?", (json.dumps(config), tid))

def delete_template(tid):
    with get_conn() as c:
        try: Path(get_template(tid)["file_path"]).unlink(missing_ok=True)
        except: pass
        c.execute("DELETE FROM templates WHERE id=?", (tid,))

def assign_template(uid, tid):
    with get_conn() as c:
        c.execute("INSERT OR IGNORE INTO user_templates VALUES(?,?)", (uid, tid))

def revoke_template(uid, tid):
    with get_conn() as c:
        c.execute("DELETE FROM user_templates WHERE user_id=? AND template_id=?", (uid, tid))

def get_user_templates(uid):
    with get_conn() as c:
        return c.execute(
            "SELECT t.* FROM templates t JOIN user_templates ut ON t.id=ut.template_id WHERE ut.user_id=? ORDER BY t.id",
            (uid,)).fetchall()

def get_assigned_template_ids(uid):
    with get_conn() as c:
        rows = c.execute("SELECT template_id FROM user_templates WHERE user_id=?", (uid,)).fetchall()
        return {r["template_id"] for r in rows}


# ─── Excel data ───────────────────────────────────────────────────────────────
def save_excel(file_name, file_path, sheet_name="Sheet1"):
    with get_conn() as c:
        cur = c.execute("INSERT INTO excel_data(file_name,file_path,sheet_name) VALUES(?,?,?)",
                        (file_name, file_path, sheet_name))
        return cur.lastrowid

def get_latest_excel():
    with get_conn() as c:
        return c.execute("SELECT * FROM excel_data ORDER BY id DESC LIMIT 1").fetchone()

def get_all_excel():
    with get_conn() as c:
        return c.execute("SELECT * FROM excel_data ORDER BY id DESC").fetchall()


# ─── Google Sheet cache ───────────────────────────────────────────────────────
def upsert_gsheet_row(username, is_active, expiry_date, max_docs, docs_done):
    with get_conn() as c:
        c.execute("""
            INSERT INTO gsheet_cache(username,is_active,expiry_date,max_documents,documents_generated,synced_at)
            VALUES(?,?,?,?,?,datetime('now'))
            ON CONFLICT(username) DO UPDATE SET
                is_active=excluded.is_active,
                expiry_date=excluded.expiry_date,
                max_documents=excluded.max_documents,
                documents_generated=excluded.documents_generated,
                synced_at=excluded.synced_at
        """, (username, 1 if is_active else 0, expiry_date, max_docs, docs_done))

def get_gsheet_row(username):
    with get_conn() as c:
        return c.execute("SELECT * FROM gsheet_cache WHERE username=?", (username,)).fetchone()

def increment_docs_generated(username):
    with get_conn() as c:
        c.execute("""
            INSERT INTO gsheet_cache(username,documents_generated)
            VALUES(?,1)
            ON CONFLICT(username) DO UPDATE SET documents_generated=documents_generated+1
        """, (username,))

def get_docs_generated(username):
    row = get_gsheet_row(username)
    return row["documents_generated"] if row else 0

def is_cache_fresh(username, max_age_sec=360):
    """Check if cache is recent enough."""
    with get_conn() as c:
        row = c.execute(
            "SELECT (strftime('%s','now') - strftime('%s',synced_at)) as age FROM gsheet_cache WHERE username=?",
            (username,)).fetchone()
        return row is not None and row["age"] < max_age_sec


# ─── Session revocation ───────────────────────────────────────────────────────
def revoke_session(username):
    with get_conn() as c:
        c.execute("INSERT OR REPLACE INTO revoked_sessions(username) VALUES(?)", (username,))

def is_session_revoked(username):
    with get_conn() as c:
        row = c.execute("SELECT 1 FROM revoked_sessions WHERE username=?", (username,)).fetchone()
        return row is not None

def clear_revocation(username):
    with get_conn() as c:
        c.execute("DELETE FROM revoked_sessions WHERE username=?", (username,))


# ─── Generation log ───────────────────────────────────────────────────────────
def log_generation(username, template_id, record_key, pdf_path):
    with get_conn() as c:
        c.execute("INSERT INTO gen_log(username,template_id,record_key,pdf_path) VALUES(?,?,?,?)",
                  (username, template_id, str(record_key), pdf_path))

def get_user_gen_log(username, limit=50):
    with get_conn() as c:
        return c.execute(
            "SELECT * FROM gen_log WHERE username=? ORDER BY generated_at DESC LIMIT ?",
            (username, limit)).fetchall()


# ─────────────────────────────────────────────────────────────────────────────
# Migration: Add new v2.1 tables (safe to call on existing DB)
# ─────────────────────────────────────────────────────────────────────────────

def migrate_v2():
    """Add new tables and columns without breaking existing data."""
    with get_conn() as conn:
        conn.executescript("""
            -- Per-user permissions granted by admin
            CREATE TABLE IF NOT EXISTS user_permissions (
                user_id              INTEGER PRIMARY KEY,
                allow_upload         INTEGER DEFAULT 0,
                allow_tmpl_select    INTEGER DEFAULT 1,
                allow_mapping_edit   INTEGER DEFAULT 0,
                updated_at           TEXT DEFAULT (datetime('now')),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            -- Per-user private Excel datasets
            CREATE TABLE IF NOT EXISTS user_excel (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id      INTEGER NOT NULL,
                file_name    TEXT NOT NULL,
                file_path    TEXT NOT NULL,
                sheet_name   TEXT DEFAULT 'Sheet1',
                uploaded_at  TEXT DEFAULT (datetime('now')),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            -- Per-user settings (default template, field mappings)
            CREATE TABLE IF NOT EXISTS user_settings (
                user_id             INTEGER PRIMARY KEY,
                default_template_id INTEGER,
                config_json         TEXT DEFAULT '{}',
                updated_at          TEXT DEFAULT (datetime('now')),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            -- Performance: generation job queue
            CREATE TABLE IF NOT EXISTS job_queue (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                username     TEXT NOT NULL,
                template_id  INTEGER NOT NULL,
                payload_json TEXT NOT NULL,
                status       TEXT DEFAULT 'pending',
                result_json  TEXT,
                created_at   TEXT DEFAULT (datetime('now')),
                finished_at  TEXT
            );
        """)


# ─── User permissions ─────────────────────────────────────────────────────────

def get_user_permissions(user_id: int) -> dict:
    with get_conn() as c:
        row = c.execute("SELECT * FROM user_permissions WHERE user_id=?", (user_id,)).fetchone()
    if row:
        return dict(row)
    return {"allow_upload": 0, "allow_tmpl_select": 1, "allow_mapping_edit": 0}

def set_user_permissions(user_id: int, allow_upload: bool,
                          allow_tmpl_select: bool, allow_mapping_edit: bool):
    with get_conn() as c:
        c.execute("""
            INSERT INTO user_permissions(user_id,allow_upload,allow_tmpl_select,allow_mapping_edit,updated_at)
            VALUES(?,?,?,?,datetime('now'))
            ON CONFLICT(user_id) DO UPDATE SET
                allow_upload=excluded.allow_upload,
                allow_tmpl_select=excluded.allow_tmpl_select,
                allow_mapping_edit=excluded.allow_mapping_edit,
                updated_at=excluded.updated_at
        """, (user_id, int(allow_upload), int(allow_tmpl_select), int(allow_mapping_edit)))


# ─── Per-user Excel ───────────────────────────────────────────────────────────

def save_user_excel(user_id: int, file_name: str, file_path: str, sheet: str = "Sheet1") -> int:
    with get_conn() as c:
        cur = c.execute(
            "INSERT INTO user_excel(user_id,file_name,file_path,sheet_name) VALUES(?,?,?,?)",
            (user_id, file_name, file_path, sheet))
        return cur.lastrowid

def get_user_excel(user_id: int):
    with get_conn() as c:
        return c.execute(
            "SELECT * FROM user_excel WHERE user_id=? ORDER BY id DESC LIMIT 1",
            (user_id,)).fetchone()

def get_all_user_excel(user_id: int) -> list:
    with get_conn() as c:
        return c.execute(
            "SELECT * FROM user_excel WHERE user_id=? ORDER BY id DESC",
            (user_id,)).fetchall()


# ─── Per-user settings ────────────────────────────────────────────────────────

def get_user_settings(user_id: int) -> dict:
    with get_conn() as c:
        row = c.execute("SELECT * FROM user_settings WHERE user_id=?", (user_id,)).fetchone()
    if row:
        import json
        d = dict(row)
        d["config"] = json.loads(d.get("config_json") or "{}")
        return d
    return {"default_template_id": None, "config": {}, "config_json": "{}"}

def save_user_settings(user_id: int, default_template_id, config: dict):
    import json
    with get_conn() as c:
        c.execute("""
            INSERT INTO user_settings(user_id,default_template_id,config_json,updated_at)
            VALUES(?,?,?,datetime('now'))
            ON CONFLICT(user_id) DO UPDATE SET
                default_template_id=excluded.default_template_id,
                config_json=excluded.config_json,
                updated_at=excluded.updated_at
        """, (user_id, default_template_id, json.dumps(config)))

def get_user_mapping(user_id: int, template_id: int) -> dict:
    """Get the user's custom field mapping for a template."""
    s = get_user_settings(user_id)
    return s["config"].get("mappings", {}).get(str(template_id), {})

def save_user_mapping(user_id: int, template_id: int, mapping: dict):
    """Save user's field mapping for a specific template."""
    s = get_user_settings(user_id)
    cfg = s["config"]
    if "mappings" not in cfg:
        cfg["mappings"] = {}
    cfg["mappings"][str(template_id)] = mapping
    dtid = s.get("default_template_id")
    save_user_settings(user_id, dtid, cfg)
