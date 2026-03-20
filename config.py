"""
config.py — Central configuration for DocGen v2.
All environment-specific settings in one place.
"""
import os
from pathlib import Path

# ─────────────────────────────────────────────────────────────────────────────
# Base paths
# ─────────────────────────────────────────────────────────────────────────────
BASE_DIR      = Path(__file__).parent
DB_PATH       = str(BASE_DIR / "docgen_v2.db")
UPLOAD_DIR    = str(BASE_DIR / "uploads")
TEMPLATE_DIR  = str(BASE_DIR / "doc_templates")
OUTPUT_DIR    = str(BASE_DIR / "output")
TEMP_DIR      = str(BASE_DIR / "temp")

for d in [UPLOAD_DIR, TEMPLATE_DIR, OUTPUT_DIR, TEMP_DIR]:
    Path(d).mkdir(exist_ok=True)

# ─────────────────────────────────────────────────────────────────────────────
# Flask
# ─────────────────────────────────────────────────────────────────────────────
SECRET_KEY          = os.environ.get("DOCGEN_SECRET", "docgen-v2-secret-key-change-in-prod")
MAX_UPLOAD_MB       = 50
SESSION_LIFETIME_H  = 8

# ─────────────────────────────────────────────────────────────────────────────
# Google Sheets remote control
# ─────────────────────────────────────────────────────────────────────────────
# The Sheet must have headers:
#   username | is_active | expiry_date | max_documents | documents_generated
GOOGLE_SHEET_ID     = os.environ.get("GOOGLE_SHEET_ID", "")
GOOGLE_SHEET_NAME   = os.environ.get("GOOGLE_SHEET_NAME", "Sheet1")

# Service account JSON key file path (for server-to-server auth)
# OR set GOOGLE_SERVICE_ACCOUNT_JSON env var with the full JSON string
GOOGLE_SA_KEY_FILE  = os.environ.get("GOOGLE_SA_KEY_FILE", str(BASE_DIR / "service_account.json"))
GOOGLE_SA_JSON      = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "")

# Fallback: public sheet CSV export (no auth needed, read-only)
# Set GOOGLE_SHEET_PUBLIC=1 and ensure sheet is published as CSV
GOOGLE_SHEET_PUBLIC = os.environ.get("GOOGLE_SHEET_PUBLIC", "0") == "1"

# Sync interval in seconds (default 5 minutes)
SYNC_INTERVAL_SEC   = int(os.environ.get("SYNC_INTERVAL_SEC", "300"))

# ─────────────────────────────────────────────────────────────────────────────
# Usage limits (local fallbacks when Sheet not reachable)
# ─────────────────────────────────────────────────────────────────────────────
DEFAULT_MAX_DOCUMENTS = 100
BULK_BATCH_SIZE       = 20   # process this many PDFs per batch

# ─────────────────────────────────────────────────────────────────────────────
# Column names in the Google Sheet
# ─────────────────────────────────────────────────────────────────────────────
COL_USERNAME    = "username"
COL_IS_ACTIVE   = "is_active"
COL_EXPIRY      = "expiry_date"
COL_MAX_DOCS    = "max_documents"
COL_DOCS_DONE   = "documents_generated"
