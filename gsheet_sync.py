"""
gsheet_sync.py — Google Sheets remote control integration.

Supports two auth methods:
  1. Service Account (recommended for production)
  2. Public CSV export (no auth, read-only, for quick setup)

Auto-syncs every SYNC_INTERVAL_SEC seconds via background thread.
Instantly revokes user sessions when is_active=FALSE in the Sheet.

Sheet structure (row 1 = header):
  username | is_active | expiry_date | max_documents | documents_generated
"""

import threading
import time
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

import requests

import database as db
from config import (
    GOOGLE_SHEET_ID, GOOGLE_SHEET_NAME,
    GOOGLE_SA_KEY_FILE, GOOGLE_SA_JSON,
    GOOGLE_SHEET_PUBLIC, SYNC_INTERVAL_SEC,
    COL_USERNAME, COL_IS_ACTIVE, COL_EXPIRY,
    COL_MAX_DOCS, COL_DOCS_DONE
)

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)

# ─────────────────────────────────────────────────────────────────────────────
# Sync state
# ─────────────────────────────────────────────────────────────────────────────
_sync_status = {
    "last_sync":    None,
    "last_success": None,
    "error":        None,
    "rows_synced":  0,
    "using_cache":  False,
}


def get_sync_status() -> dict:
    return dict(_sync_status)


# ─────────────────────────────────────────────────────────────────────────────
# Google Sheets API: get access token via Service Account JWT
# ─────────────────────────────────────────────────────────────────────────────

def _get_sa_credentials() -> Optional[dict]:
    """Load service account credentials from file or env var."""
    if GOOGLE_SA_JSON:
        try:
            return json.loads(GOOGLE_SA_JSON)
        except Exception as e:
            logger.error(f"[GSHEET] Failed to parse GOOGLE_SERVICE_ACCOUNT_JSON: {e}")
    if Path(GOOGLE_SA_KEY_FILE).exists():
        try:
            return json.loads(Path(GOOGLE_SA_KEY_FILE).read_text())
        except Exception as e:
            logger.error(f"[GSHEET] Failed to read service account key file: {e}")
    return None


def _get_access_token(creds: dict) -> Optional[str]:
    """Generate OAuth2 access token from service account credentials using JWT."""
    import base64
    import hmac
    import hashlib
    import time as _time

    try:
        # Build JWT
        header  = {"alg": "RS256", "typ": "JWT"}
        now     = int(_time.time())
        payload = {
            "iss":   creds["client_email"],
            "scope": "https://www.googleapis.com/auth/spreadsheets",
            "aud":   "https://oauth2.googleapis.com/token",
            "iat":   now,
            "exp":   now + 3600,
        }

        def b64url(data: bytes) -> str:
            return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

        hdr_enc  = b64url(json.dumps(header).encode())
        pay_enc  = b64url(json.dumps(payload).encode())
        to_sign  = f"{hdr_enc}.{pay_enc}".encode()

        # Sign with RSA private key using cryptography library if available
        try:
            from cryptography.hazmat.primitives import hashes, serialization
            from cryptography.hazmat.primitives.asymmetric import padding

            private_key = serialization.load_pem_private_key(
                creds["private_key"].encode(), password=None)
            signature = private_key.sign(to_sign, padding.PKCS1v15(), hashes.SHA256())
        except ImportError:
            # Fallback: use subprocess openssl
            import subprocess, tempfile, os
            with tempfile.NamedTemporaryFile(mode='w', suffix='.pem', delete=False) as f:
                f.write(creds["private_key"])
                keyfile = f.name
            try:
                result = subprocess.run(
                    ['openssl', 'dgst', '-sha256', '-sign', keyfile],
                    input=to_sign, capture_output=True, timeout=10)
                signature = result.stdout
            finally:
                os.unlink(keyfile)

        sig_enc = b64url(signature)
        jwt_token = f"{hdr_enc}.{pay_enc}.{sig_enc}"

        # Exchange JWT for access token
        resp = requests.post(
            "https://oauth2.googleapis.com/token",
            data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion":  jwt_token,
            },
            timeout=15
        )
        data = resp.json()
        return data.get("access_token")
    except Exception as e:
        logger.error(f"[GSHEET] Access token error: {e}")
        return None


# ─────────────────────────────────────────────────────────────────────────────
# Read Sheet data
# ─────────────────────────────────────────────────────────────────────────────

def _fetch_sheet_via_api(sheet_id: str, sheet_name: str, token: str) -> Optional[list]:
    """Fetch sheet data via Google Sheets REST API."""
    url = (f"https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}"
           f"/values/{requests.utils.quote(sheet_name)}!A:Z")
    try:
        resp = requests.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=15)
        resp.raise_for_status()
        data   = resp.json()
        values = data.get("values", [])
        if len(values) < 2:
            return []
        headers = [h.strip().lower() for h in values[0]]
        rows    = []
        for row in values[1:]:
            # Pad row to header length
            padded = row + [""] * (len(headers) - len(row))
            rows.append(dict(zip(headers, padded)))
        return rows
    except Exception as e:
        logger.error(f"[GSHEET] API fetch error: {e}")
        return None


def _fetch_sheet_public_csv(sheet_id: str) -> Optional[list]:
    """Fetch public sheet as CSV (no auth needed). Sheet must be published."""
    url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=csv"
    try:
        import csv, io
        resp = requests.get(url, timeout=15)
        resp.raise_for_status()
        reader  = csv.DictReader(io.StringIO(resp.text))
        headers = {k.strip().lower(): k for k in reader.fieldnames or []}
        rows    = []
        for raw_row in reader:
            row = {k.strip().lower(): v.strip() for k, v in raw_row.items()}
            rows.append(row)
        return rows
    except Exception as e:
        logger.error(f"[GSHEET] Public CSV fetch error: {e}")
        return None


def _write_back_count(sheet_id: str, token: str, username: str, count: int):
    """Write updated documents_generated count back to Google Sheet."""
    # First find the row number
    try:
        rows = _fetch_sheet_via_api(sheet_id, GOOGLE_SHEET_NAME, token)
        if not rows:
            return
        # Find column letter for documents_generated
        headers_url = (f"https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}"
                       f"/values/{requests.utils.quote(GOOGLE_SHEET_NAME)}!1:1")
        resp   = requests.get(headers_url, headers={"Authorization": f"Bearer {token}"}, timeout=10)
        hdrs   = resp.json().get("values", [[]])[0]
        col_idx = None
        row_idx = None
        for i, h in enumerate(hdrs):
            if h.strip().lower() == COL_DOCS_DONE:
                col_idx = i
                break

        rows_url = (f"https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}"
                    f"/values/{requests.utils.quote(GOOGLE_SHEET_NAME)}!A:A")
        resp2   = requests.get(rows_url, headers={"Authorization": f"Bearer {token}"}, timeout=10)
        col_a   = resp2.json().get("values", [])
        for i, cell in enumerate(col_a):
            if cell and cell[0].strip() == username:
                row_idx = i + 1  # 1-indexed
                break

        if col_idx is not None and row_idx is not None:
            import string
            col_letter = string.ascii_uppercase[col_idx]
            range_notation = f"{GOOGLE_SHEET_NAME}!{col_letter}{row_idx}"
            update_url = (f"https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}"
                          f"/values/{requests.utils.quote(range_notation)}?valueInputOption=RAW")
            requests.put(update_url,
                         headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                         json={"values": [[str(count)]]},
                         timeout=10)
    except Exception as e:
        logger.warning(f"[GSHEET] Write-back error for {username}: {e}")


# ─────────────────────────────────────────────────────────────────────────────
# Core sync logic
# ─────────────────────────────────────────────────────────────────────────────

def sync_once() -> bool:
    """
    Pull latest data from Google Sheet and update local cache.
    Revokes sessions for users with is_active=FALSE.
    Returns True on success.
    """
    if not GOOGLE_SHEET_ID:
        logger.warning("[GSHEET] No GOOGLE_SHEET_ID configured. Skipping sync.")
        _sync_status["error"] = "No Google Sheet ID configured"
        _sync_status["using_cache"] = True
        return False

    _sync_status["last_sync"] = datetime.now().isoformat()
    rows = None

    # Try service account auth first
    if not GOOGLE_SHEET_PUBLIC:
        creds = _get_sa_credentials()
        if creds:
            token = _get_access_token(creds)
            if token:
                rows = _fetch_sheet_via_api(GOOGLE_SHEET_ID, GOOGLE_SHEET_NAME, token)
                # Store token for write-backs
                _sync_status["_token"] = token

    # Fallback to public CSV
    if rows is None and GOOGLE_SHEET_PUBLIC:
        rows = _fetch_sheet_public_csv(GOOGLE_SHEET_ID)

    if rows is None:
        _sync_status["error"]       = f"Sheet fetch failed at {datetime.now().strftime('%H:%M:%S')}"
        _sync_status["using_cache"] = True
        logger.warning("[GSHEET] Sync failed – using cached data")
        return False

    # Process rows
    count = 0
    for row in rows:
        username = row.get(COL_USERNAME, "").strip()
        if not username:
            continue

        is_active = str(row.get(COL_IS_ACTIVE, "TRUE")).strip().upper() not in ("FALSE", "0", "NO", "INACTIVE")
        expiry    = row.get(COL_EXPIRY, "").strip()
        max_docs  = int(row.get(COL_MAX_DOCS, 100) or 100)
        docs_done = int(row.get(COL_DOCS_DONE, 0)  or 0)

        # Check expiry date
        if expiry:
            try:
                exp_dt = datetime.strptime(expiry, "%Y-%m-%d")
                if datetime.now() > exp_dt:
                    is_active = False
            except ValueError:
                pass

        # Upsert into local cache
        db.upsert_gsheet_row(username, is_active, expiry, max_docs, docs_done)

        # Instantly revoke if deactivated
        if not is_active:
            db.revoke_session(username)
            logger.info(f"[GSHEET] Session revoked for inactive user: {username}")

        count += 1

    _sync_status["last_success"] = datetime.now().isoformat()
    _sync_status["error"]        = None
    _sync_status["rows_synced"]  = count
    _sync_status["using_cache"]  = False
    logger.info(f"[GSHEET] Synced {count} rows successfully")
    return True


def sync_count_to_sheet(username: str, new_count: int):
    """Write updated document count back to Google Sheet (best effort)."""
    token = _sync_status.get("_token")
    if token and GOOGLE_SHEET_ID and not GOOGLE_SHEET_PUBLIC:
        threading.Thread(
            target=_write_back_count,
            args=(GOOGLE_SHEET_ID, token, username, new_count),
            daemon=True
        ).start()


# ─────────────────────────────────────────────────────────────────────────────
# Background scheduler thread
# ─────────────────────────────────────────────────────────────────────────────

_sync_thread: Optional[threading.Thread] = None
_stop_event = threading.Event()


def _sync_loop():
    """Background thread: sync on startup, then every SYNC_INTERVAL_SEC."""
    logger.info(f"[GSHEET] Sync thread started (interval={SYNC_INTERVAL_SEC}s)")
    sync_once()  # immediate first sync
    while not _stop_event.is_set():
        _stop_event.wait(timeout=SYNC_INTERVAL_SEC)
        if not _stop_event.is_set():
            sync_once()


def start_sync_thread():
    global _sync_thread
    if _sync_thread and _sync_thread.is_alive():
        return
    _stop_event.clear()
    _sync_thread = threading.Thread(target=_sync_loop, daemon=True, name="gsheet-sync")
    _sync_thread.start()
    logger.info("[GSHEET] Background sync thread launched")


def stop_sync_thread():
    _stop_event.set()
    if _sync_thread:
        _sync_thread.join(timeout=5)


# ─────────────────────────────────────────────────────────────────────────────
# Usage control helpers
# ─────────────────────────────────────────────────────────────────────────────

def check_user_access(username: str) -> dict:
    """
    Returns dict with:
      allowed    bool
      reason     str  (if not allowed)
      remaining  int  (documents remaining)
    """
    row = db.get_gsheet_row(username)

    if row is None:
        # Not in Sheet → use local defaults
        local_gen = db.get_docs_generated(username)
        return {"allowed": True, "reason": "", "remaining": 100 - local_gen}

    if not row["is_active"]:
        db.revoke_session(username)
        return {"allowed": False, "reason": "Access revoked by admin.", "remaining": 0}

    if row["expiry_date"]:
        try:
            if datetime.now() > datetime.strptime(row["expiry_date"], "%Y-%m-%d"):
                return {"allowed": False, "reason": f"Account expired on {row['expiry_date']}.", "remaining": 0}
        except ValueError:
            pass

    remaining = row["max_documents"] - row["documents_generated"]
    if remaining <= 0:
        return {"allowed": False, "reason": f"Document limit reached ({row['max_documents']}).", "remaining": 0}

    return {"allowed": True, "reason": "", "remaining": remaining}


def record_generation(username: str, count: int = 1):
    """Increment counter locally and push back to Sheet."""
    for _ in range(count):
        db.increment_docs_generated(username)
    row = db.get_gsheet_row(username)
    if row:
        sync_count_to_sheet(username, row["documents_generated"])
