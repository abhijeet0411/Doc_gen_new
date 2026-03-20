"""
excel_reader.py — Smart Excel loader with per-user data isolation.

Priority order for data source:
  1. User's own Excel (storage/{username}/data.xlsx)  ← if exists
  2. Global admin Excel (uploads/)                    ← fallback

This allows users to work with their own dataset without affecting others.
Supports partial matching search on any column (case-insensitive).
"""
import pandas as pd
from pathlib import Path
from typing import Optional
import logging

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# Cache layer (per data-source path)
# ─────────────────────────────────────────────────────────────────────────────
_cache: dict[str, pd.DataFrame] = {}   # path → DataFrame

def _get_cached(path: str, force: bool = False) -> Optional[pd.DataFrame]:
    if not force and path in _cache:
        return _cache[path]
    if not Path(path).exists():
        return None
    try:
        df = pd.read_excel(path, dtype=str)
        df.columns = [str(c).strip() for c in df.columns]
        df = df.fillna("")
        _cache[path] = df
        return df
    except Exception as e:
        logger.error(f"[EXCEL] Load error {path}: {e}")
        return None

def invalidate(path: str = None):
    """Invalidate one path or entire cache."""
    if path:
        _cache.pop(path, None)
    else:
        _cache.clear()

def invalidate_user(username: str):
    """Invalidate only a specific user's cache entry."""
    import user_storage as us
    p = us.get_user_excel_path(username)
    if p:
        _cache.pop(p, None)


# ─────────────────────────────────────────────────────────────────────────────
# Load with user-aware fallback
# ─────────────────────────────────────────────────────────────────────────────

def _get_global_excel_path() -> Optional[str]:
    import database as db
    rec = db.get_latest_excel()
    if not rec:
        return None
    p = rec["file_path"]
    return p if Path(p).exists() else None


def load_df_for_user(username: str, force: bool = False) -> Optional[pd.DataFrame]:
    """
    Load Excel for a specific user.
    Uses their own data.xlsx if it exists, else falls back to global.
    """
    import user_storage as us
    user_path = us.get_user_excel_path(username)
    if user_path:
        df = _get_cached(user_path, force)
        if df is not None:
            return df
    # Fallback to global
    global_path = _get_global_excel_path()
    if global_path:
        return _get_cached(global_path, force)
    return None


def load_df(force: bool = False) -> Optional[pd.DataFrame]:
    """Load global Excel (for admin use and legacy compatibility)."""
    path = _get_global_excel_path()
    return _get_cached(path, force) if path else None


# ─────────────────────────────────────────────────────────────────────────────
# Column helpers
# ─────────────────────────────────────────────────────────────────────────────

def get_columns(username: str = None) -> list[str]:
    df = load_df_for_user(username) if username else load_df()
    return list(df.columns) if df is not None else []

def get_sample_row(username: str = None) -> dict:
    df = load_df_for_user(username) if username else load_df()
    return df.iloc[0].to_dict() if df is not None and not df.empty else {}

def get_all_records(username: str = None, max_rows: int = 500) -> list[dict]:
    df = load_df_for_user(username) if username else load_df()
    if df is None or df.empty:
        return []
    return df.head(max_rows).to_dict(orient="records")

def get_total_rows(username: str = None) -> int:
    df = load_df_for_user(username) if username else load_df()
    return len(df) if df is not None else 0


# ─────────────────────────────────────────────────────────────────────────────
# Search
# ─────────────────────────────────────────────────────────────────────────────

def search(query: str, username: str = None,
           cols: list = None, max_results: int = 100) -> list[dict]:
    """
    Partial, case-insensitive search across columns.
    Uses user's own Excel if available.
    """
    df = load_df_for_user(username) if username else load_df()
    if df is None or df.empty or not query:
        return []
    q     = query.strip().lower()
    scols = cols if cols else df.columns.tolist()
    mask  = pd.Series([False] * len(df))
    for col in scols:
        if col in df.columns:
            mask |= df[col].str.lower().str.contains(q, na=False, regex=False)
    return df[mask].head(max_results).to_dict(orient="records")

def get_rows_by_indices(indices: list[int], username: str = None) -> list[dict]:
    df = load_df_for_user(username) if username else load_df()
    if df is None:
        return []
    valid = [i for i in indices if 0 <= i < len(df)]
    return df.iloc[valid].to_dict(orient="records")


# ─────────────────────────────────────────────────────────────────────────────
# Column detection heuristics
# ─────────────────────────────────────────────────────────────────────────────

def detect_name_col(df: pd.DataFrame) -> Optional[str]:
    hints = ["name","student","candidate","participant","full name"]
    for c in df.columns:
        if any(h in c.lower() for h in hints):
            return c
    return None

def detect_roll_col(df: pd.DataFrame) -> Optional[str]:
    hints = ["roll","id","number","reg","enrollment","seat","no"]
    for c in df.columns:
        if any(h in c.lower() for h in hints):
            return c
    return None

def get_search_cols(username: str = None) -> dict:
    df = load_df_for_user(username) if username else load_df()
    if df is None:
        return {"name": None, "roll": None, "all": []}
    return {
        "name": detect_name_col(df),
        "roll": detect_roll_col(df),
        "all":  df.columns.tolist(),
    }

def get_data_source_label(username: str) -> str:
    """UI label indicating which data source is active."""
    import user_storage as us
    if us.user_excel_exists(username):
        return "Your own dataset"
    path = _get_global_excel_path()
    return "Shared dataset (admin)" if path else "No data loaded"
