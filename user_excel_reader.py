"""
user_excel_reader.py — Smart Excel reader that checks user-private data first,
then falls back to the global admin-uploaded dataset.

Priority:  User's own /storage/{username}/data.xlsx  >  Global admin dataset

This ensures data isolation: users only ever see records they should see.
"""

import pandas as pd
from pathlib import Path
from typing import Optional
import user_storage as us
import database as db

# In-memory cache:  {username: {"path": str, "df": DataFrame}}
_user_cache: dict[str, dict] = {}
# Global fallback cache (reuses existing excel_reader logic)
_global_cache: dict = {"path": None, "df": None}


# ─────────────────────────────────────────────────────────────────────────────
# Load helpers
# ─────────────────────────────────────────────────────────────────────────────

def _load_file(path: str, sheet: str = "Sheet1") -> Optional[pd.DataFrame]:
    try:
        df = pd.read_excel(path, sheet_name=sheet, dtype=str)
        df.columns = [str(c).strip() for c in df.columns]
        return df.fillna("")
    except Exception as e:
        print(f"[EXCEL] Load error {path}: {e}")
        return None


def load_for_user(username: str, force: bool = False) -> Optional[pd.DataFrame]:
    """
    Load the most appropriate DataFrame for this user.
    Checks user-private storage first, then global admin data.
    """
    # 1. Try user's private Excel
    excel_path = us.get_excel_path(username)
    if excel_path and excel_path.exists():
        path_str = str(excel_path)
        cached = _user_cache.get(username, {})
        if not force and cached.get("path") == path_str and cached.get("df") is not None:
            return cached["df"]
        df = _load_file(path_str)
        if df is not None:
            _user_cache[username] = {"path": path_str, "df": df}
            return df

    # 2. Fall back to global admin dataset
    rec = db.get_latest_excel()
    if not rec:
        return None
    path_str = rec["file_path"]
    sheet    = rec["sheet_name"] if rec["sheet_name"] else "Sheet1"
    if not force and _global_cache.get("path") == path_str and _global_cache.get("df") is not None:
        return _global_cache["df"]
    df = _load_file(path_str, sheet)
    if df is not None:
        _global_cache.update({"path": path_str, "df": df})
    return df


def invalidate_user_cache(username: str):
    _user_cache.pop(username, None)


def invalidate_global_cache():
    _global_cache.update({"path": None, "df": None})


# ─────────────────────────────────────────────────────────────────────────────
# Search & retrieval (same API as excel_reader.py but user-aware)
# ─────────────────────────────────────────────────────────────────────────────

def get_columns(username: str) -> list[str]:
    df = load_for_user(username)
    return list(df.columns) if df is not None else []


def get_all_records(username: str, max_rows: int = 500) -> list[dict]:
    df = load_for_user(username)
    if df is None or df.empty:
        return []
    return df.head(max_rows).to_dict(orient="records")


def search(username: str, query: str, max_results: int = 100) -> list[dict]:
    """Partial case-insensitive search across all columns."""
    df = load_for_user(username)
    if df is None or df.empty or not query:
        return []
    q    = query.strip().lower()
    mask = pd.Series([False] * len(df))
    for col in df.columns:
        mask |= df[col].str.lower().str.contains(q, na=False, regex=False)
    return df[mask].head(max_results).to_dict(orient="records")


def get_data_source(username: str) -> dict:
    """Return info about which data source is active for this user."""
    private = us.get_excel_path(username)
    if private and private.exists():
        return {
            "source": "private",
            "label":  f"Your data: {private.name}",
            "icon":   "person-fill",
            "size_kb": round(private.stat().st_size / 1024, 1),
        }
    rec = db.get_latest_excel()
    if rec:
        return {
            "source": "global",
            "label":  f"Shared data: {rec['file_name']}",
            "icon":   "database-fill",
            "size_kb": 0,
        }
    return {"source": "none", "label": "No data loaded", "icon": "exclamation-circle"}


def get_sample_row(username: str) -> dict:
    df = load_for_user(username)
    return df.iloc[0].to_dict() if df is not None and not df.empty else {}
