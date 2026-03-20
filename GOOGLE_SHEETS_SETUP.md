# Google Sheets Remote Control — Setup Guide

## Step 1 — Create the Google Sheet

Create a new Google Sheet with **exactly** these column headers in Row 1:

| username | is_active | expiry_date | max_documents | documents_generated |
|----------|-----------|-------------|---------------|---------------------|
| marksheet_clerk | TRUE | 2025-12-31 | 100 | 0 |
| cert_officer | TRUE | | 50 | 0 |
| super_user | FALSE | | 200 | 7 |

- `is_active`: TRUE or FALSE — set FALSE to instantly revoke access
- `expiry_date`: YYYY-MM-DD format, or leave blank for no expiry
- `max_documents`: maximum total documents this user can generate
- `documents_generated`: auto-updated by the system after each generation

---

## Step 2 — Create a Service Account (for write access)

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a new project (or use existing)
3. Enable **Google Sheets API**
4. Go to **IAM & Admin → Service Accounts → Create Service Account**
5. Give it any name (e.g. `docgen-sync`)
6. Click **Create → Continue → Done**
7. Click the service account → **Keys → Add Key → JSON**
8. Download the JSON key file → save as `service_account.json` in the project folder

---

## Step 3 — Share the Sheet with the Service Account

1. Open your Google Sheet
2. Click **Share**
3. Paste the service account email (from the JSON file: `client_email` field)
4. Set permission to **Editor** (needed for write-back of `documents_generated`)
5. Click **Send**

---

## Step 4 — Set Environment Variables

```bash
# Required
export GOOGLE_SHEET_ID="your_sheet_id_here"
# (Get from sheet URL: docs.google.com/spreadsheets/d/THIS_PART/edit)

# Optional — defaults to service_account.json in project dir
export GOOGLE_SA_KEY_FILE="/path/to/service_account.json"

# OR paste full JSON directly (for cloud deployments)
export GOOGLE_SERVICE_ACCOUNT_JSON='{"type":"service_account","project_id":...}'

# Optional — sheet tab name (default: Sheet1)
export GOOGLE_SHEET_NAME="Sheet1"

# Optional — sync interval in seconds (default: 300 = 5 minutes)
export SYNC_INTERVAL_SEC=300
```

---

## Alternative: Public Sheet (Read-Only, No Auth)

For a simpler setup without service accounts:

1. In your Google Sheet: **File → Share → Publish to web → CSV**
2. Copy the Sheet ID from the URL
3. Set environment variables:

```bash
export GOOGLE_SHEET_ID="your_sheet_id"
export GOOGLE_SHEET_PUBLIC=1
```

**Limitation:** Write-back (updating `documents_generated`) won't work in public mode.

---

## How Remote Control Works

```
Admin changes Google Sheet
         │
         ▼
Background thread (every 5 min)
         │
         ▼
Fetch latest Sheet data via API
         │
    ┌────┴──────────────┐
    │ is_active = FALSE  │──► revoke_session(username) → user gets logged out instantly
    │                    │    on their NEXT request
    └────┬──────────────┘
         │ is_active = TRUE
         ▼
Check expiry_date and max_documents
         │
    ┌────┴──────────────┐
    │ Over quota?        │──► Block generation, show error
    └────┬──────────────┘
         │ Under quota
         ▼
Allow document generation
         │
         ▼
Increment documents_generated
Write back to Google Sheet
```

---

## Failsafe Behavior

If Google Sheet is unreachable:
- App uses **locally cached data** from SQLite
- Warning banner shown in admin dashboard
- Users can still generate documents up to their cached quota
- Cache is refreshed next time Sheet becomes reachable
