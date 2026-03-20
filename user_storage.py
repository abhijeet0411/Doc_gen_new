"""
user_storage.py — Per-user isolated storage system.

Each user gets a dedicated folder:
  storage/{username}/
    data.xlsx          ← user's own Excel dataset
    config.json        ← preferences: default_template, field_mapping, etc.
    output/            ← user's generated documents

Strict isolation: users can only read/write their OWN folder.
Admins can read any folder for oversight.
"""
import json
import shutil
import logging
from pathlib import Path
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)

STORAGE_ROOT = Path("storage")


# ─────────────────────────────────────────────────────────────────────────────
# Directory helpers
# ─────────────────────────────────────────────────────────────────────────────

def user_dir(username: str) -> Path:
    """Return (and create if needed) the user's storage directory."""
    d = STORAGE_ROOT / _safe(username)
    d.mkdir(parents=True, exist_ok=True)
    (d / "output").mkdir(exist_ok=True)
    return d

def _safe(username: str) -> str:
    """Sanitise username for use as a directory name."""
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in username)

def user_output_dir(username: str) -> Path:
    d = user_dir(username) / "output"
    d.mkdir(exist_ok=True)
    return d


# ─────────────────────────────────────────────────────────────────────────────
# Per-user config  (config.json)
# ─────────────────────────────────────────────────────────────────────────────

_DEFAULT_CONFIG = {
    "default_template_id": None,   # int  — template id chosen by user
    "field_mapping":       {},     # {template_id: {placeholder: column}}
    "preferred_columns":   [],     # columns to show in search results
    "last_search":         "",     # remember last search query
    "updated_at":          None,
}

def load_config(username: str) -> dict:
    cfg_path = user_dir(username) / "config.json"
    if cfg_path.exists():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            # Merge with defaults so new keys are always present
            merged = {**_DEFAULT_CONFIG, **data}
            return merged
        except Exception as e:
            logger.warning(f"[STORAGE] Config load error for {username}: {e}")
    return dict(_DEFAULT_CONFIG)


def save_config(username: str, config: dict) -> bool:
    try:
        config["updated_at"] = datetime.now().isoformat()
        cfg_path = user_dir(username) / "config.json"
        cfg_path.write_text(json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8")
        return True
    except Exception as e:
        logger.error(f"[STORAGE] Config save error for {username}: {e}")
        return False


def update_config(username: str, **kwargs) -> bool:
    """Patch specific keys in the user config."""
    cfg = load_config(username)
    cfg.update(kwargs)
    return save_config(username, cfg)


def get_default_template_id(username: str) -> Optional[int]:
    return load_config(username).get("default_template_id")


def set_default_template(username: str, template_id: int) -> bool:
    return update_config(username, default_template_id=template_id)


def get_user_mapping(username: str, template_id: int) -> dict:
    """Get per-user field mapping for a specific template."""
    cfg = load_config(username)
    return cfg.get("field_mapping", {}).get(str(template_id), {})


def save_user_mapping(username: str, template_id: int, mapping: dict) -> bool:
    """Save per-user field mapping override for a template."""
    cfg = load_config(username)
    if "field_mapping" not in cfg:
        cfg["field_mapping"] = {}
    cfg["field_mapping"][str(template_id)] = mapping
    return save_config(username, cfg)


# ─────────────────────────────────────────────────────────────────────────────
# Per-user Excel data
# ─────────────────────────────────────────────────────────────────────────────

def get_user_excel_path(username: str) -> Optional[str]:
    """Return path to user's own Excel file, or None if not uploaded."""
    for ext in [".xlsx", ".xls"]:
        p = user_dir(username) / f"data{ext}"
        if p.exists():
            return str(p)
    return None


def save_user_excel(username: str, file_obj, filename: str) -> str:
    """Save an uploaded Excel file to the user's storage folder."""
    ext  = Path(filename).suffix.lower()
    dest = user_dir(username) / f"data{ext}"
    # Remove old versions
    for old in [user_dir(username) / "data.xlsx", user_dir(username) / "data.xls"]:
        old.unlink(missing_ok=True)
    file_obj.save(str(dest))
    logger.info(f"[STORAGE] Excel saved for {username}: {dest}")
    return str(dest)


def user_excel_exists(username: str) -> bool:
    return get_user_excel_path(username) is not None


# ─────────────────────────────────────────────────────────────────────────────
# Per-user output files
# ─────────────────────────────────────────────────────────────────────────────

def list_user_outputs(username: str) -> list[dict]:
    """List all generated files for this user."""
    out = []
    for f in sorted(user_output_dir(username).iterdir(),
                    key=lambda p: p.stat().st_mtime, reverse=True):
        if f.is_file() and f.suffix in (".pdf", ".docx", ".zip"):
            out.append({
                "name":     f.name,
                "path":     str(f),
                "size_kb":  round(f.stat().st_size / 1024, 1),
                "modified": datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
            })
    return out


def validate_user_file_access(username: str, filename: str) -> Optional[str]:
    """
    Security: verify a filename belongs to this user's output dir.
    Returns the full safe path if valid, None if suspicious.
    """
    # Prevent path traversal
    if ".." in filename or "/" in filename or "\\" in filename:
        return None
    p = user_output_dir(username) / filename
    if p.exists() and p.is_file():
        return str(p)
    # Also allow global output dir (for backwards compat)
    global_p = Path("output") / filename
    if global_p.exists() and global_p.is_file():
        return str(global_p)
    return None


# ─────────────────────────────────────────────────────────────────────────────
# Storage summary (admin oversight)
# ─────────────────────────────────────────────────────────────────────────────

def get_all_user_storage_summary() -> list[dict]:
    """Admin view: storage usage per user."""
    summary = []
    if not STORAGE_ROOT.exists():
        return summary
    for d in STORAGE_ROOT.iterdir():
        if d.is_dir():
            excel = get_user_excel_path(d.name)
            cfg   = load_config(d.name)
            outputs = list_user_outputs(d.name)
            total_kb = sum(f["size_kb"] for f in outputs)
            summary.append({
                "username":        d.name,
                "has_excel":       excel is not None,
                "output_count":    len(outputs),
                "total_kb":        round(total_kb, 1),
                "default_template": cfg.get("default_template_id"),
            })
    return summary
