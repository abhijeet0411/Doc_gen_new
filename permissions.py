"""
permissions.py — Per-user permission system with admin control.

Admins set permissions per-user in DB.
Users have ZERO permissions by default — admin must explicitly grant each one.

Permission flags:
  allow_excel_upload      → user can upload their own Excel dataset
  allow_template_select   → user can change their default template
  allow_mapping_edit      → user can override field mappings

All stored in user_permissions table. Falls back to safe defaults (all False).
"""
import json
import logging
from typing import Optional
import database as db

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# DB schema (added via init_permissions_table)
# ─────────────────────────────────────────────────────────────────────────────

def init_permissions_table():
    """Add permissions table to existing DB (idempotent)."""
    with db.get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_permissions (
                user_id                INTEGER PRIMARY KEY,
                allow_excel_upload     INTEGER DEFAULT 0,
                allow_template_select  INTEGER DEFAULT 1,
                allow_mapping_edit     INTEGER DEFAULT 0,
                updated_at             TEXT DEFAULT (datetime('now')),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)
        # Add per-user Excel tracking table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_excel (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id     INTEGER NOT NULL UNIQUE,
                file_name   TEXT NOT NULL,
                file_path   TEXT NOT NULL,
                sheet_name  TEXT DEFAULT 'Sheet1',
                uploaded_at TEXT DEFAULT (datetime('now')),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)


# ─────────────────────────────────────────────────────────────────────────────
# Read permissions
# ─────────────────────────────────────────────────────────────────────────────

_SAFE_DEFAULTS = {
    "allow_excel_upload":    False,
    "allow_template_select": True,   # harmless — only affects their own UI
    "allow_mapping_edit":    False,
}

def get_permissions(user_id: int) -> dict:
    """Get all permissions for a user. Returns safe defaults if not set."""
    with db.get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM user_permissions WHERE user_id=?", (user_id,)
        ).fetchone()
    if row is None:
        return dict(_SAFE_DEFAULTS)
    return {
        "allow_excel_upload":    bool(row["allow_excel_upload"]),
        "allow_template_select": bool(row["allow_template_select"]),
        "allow_mapping_edit":    bool(row["allow_mapping_edit"]),
    }


def can_upload_excel(user_id: int) -> bool:
    return get_permissions(user_id)["allow_excel_upload"]

def can_select_template(user_id: int) -> bool:
    return get_permissions(user_id)["allow_template_select"]

def can_edit_mapping(user_id: int) -> bool:
    return get_permissions(user_id)["allow_mapping_edit"]


# ─────────────────────────────────────────────────────────────────────────────
# Write permissions (admin only)
# ─────────────────────────────────────────────────────────────────────────────

def set_permissions(user_id: int,
                    allow_excel_upload: bool    = False,
                    allow_template_select: bool = True,
                    allow_mapping_edit: bool    = False) -> None:
    with db.get_conn() as conn:
        conn.execute("""
            INSERT INTO user_permissions
                (user_id, allow_excel_upload, allow_template_select, allow_mapping_edit, updated_at)
            VALUES (?,?,?,?,datetime('now'))
            ON CONFLICT(user_id) DO UPDATE SET
                allow_excel_upload    = excluded.allow_excel_upload,
                allow_template_select = excluded.allow_template_select,
                allow_mapping_edit    = excluded.allow_mapping_edit,
                updated_at            = excluded.updated_at
        """, (user_id,
              1 if allow_excel_upload    else 0,
              1 if allow_template_select else 0,
              1 if allow_mapping_edit    else 0))


def toggle_permission(user_id: int, perm_name: str) -> bool:
    """Toggle a single permission. Returns new value."""
    valid = {"allow_excel_upload", "allow_template_select", "allow_mapping_edit"}
    if perm_name not in valid:
        raise ValueError(f"Unknown permission: {perm_name}")
    perms = get_permissions(user_id)
    new_val = not perms[perm_name]
    perms[perm_name] = new_val
    set_permissions(user_id, **perms)
    return new_val


# ─────────────────────────────────────────────────────────────────────────────
# Per-user Excel store (DB layer)
# ─────────────────────────────────────────────────────────────────────────────

def save_user_excel_record(user_id: int, file_name: str,
                           file_path: str, sheet_name: str = "Sheet1") -> None:
    with db.get_conn() as conn:
        conn.execute("""
            INSERT INTO user_excel (user_id, file_name, file_path, sheet_name, uploaded_at)
            VALUES (?,?,?,?,datetime('now'))
            ON CONFLICT(user_id) DO UPDATE SET
                file_name   = excluded.file_name,
                file_path   = excluded.file_path,
                sheet_name  = excluded.sheet_name,
                uploaded_at = excluded.uploaded_at
        """, (user_id, file_name, file_path, sheet_name))


def get_user_excel_record(user_id: int):
    with db.get_conn() as conn:
        return conn.execute(
            "SELECT * FROM user_excel WHERE user_id=?", (user_id,)
        ).fetchone()
