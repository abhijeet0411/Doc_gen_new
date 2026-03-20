# DocGen v2 — Enhanced Document Generation System

Role-based document generation with Google Sheets remote control,
bulk operations, instant logout, usage limits, Print All, and Download All.

---

## Features

| Feature | Admin | User |
|---|---|---|
| Login with secure passwords | ✓ | ✓ |
| Role-based access control | ✓ | ✓ |
| Google Sheets remote control | ✓ (configure) | (controlled by) |
| Auto-sync every 5 minutes | ✓ | — |
| Instant session revocation | ✓ | — |
| Manage users (CRUD + revoke) | ✓ | — |
| Upload Excel master data | ✓ | — |
| Upload DOCX templates | ✓ | — |
| Map placeholders to columns | ✓ | — |
| Assign templates to users | ✓ | — |
| Set usage quotas per user | ✓ (via Sheet) | — |
| Search records (partial match) | — | ✓ |
| Select single / multiple / all | — | ✓ |
| Preview document | — | ✓ |
| Generate single document | — | ✓ |
| Generate bulk (100+ docs) | — | ✓ |
| **Print All** (merged PDF) | — | ✓ |
| **Download All** (ZIP) | — | ✓ |
| Usage quota enforcement | — | ✓ |
| Instant logout on revocation | — | ✓ |

---

## Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt
sudo apt-get install -y libreoffice poppler-utils

# 2. Setup sample data
python setup_demo.py

# 3. Run
python app.py
# → http://127.0.0.1:5000
```

## Default Accounts

| Username | Password | Role | Quota |
|---|---|---|---|
| admin | admin123 | Admin | unlimited |
| marksheet_clerk | clerk123 | User | 50 docs |
| cert_officer | cert123 | User | 50 docs |
| super_user | super123 | User | 200 docs |

---

## Google Sheets Remote Control

See `GOOGLE_SHEETS_SETUP.md` for full instructions.

**Sheet structure:**
```
| username | is_active | expiry_date | max_documents | documents_generated |
```

- Set `is_active = FALSE` → user is logged out on their next request
- Set `expiry_date = 2025-01-01` → account auto-expires
- Set `max_documents = 50` → blocks generation after 50 documents
- `documents_generated` is updated automatically by the system

```bash
export GOOGLE_SHEET_ID="your_sheet_id"
export GOOGLE_SA_KEY_FILE="service_account.json"
python app.py
```

---

## Print All — How It Works

**Problem:** Opening 50 PDFs as separate browser windows is terrible UX.

**Solution:** All generated PDFs are merged into a **single combined PDF** server-side using `pypdf`. The user clicks **Print All** → one browser tab opens → one print dialog.

```
Generate 50 individual PDFs
        │
        ▼
pypdf.PdfWriter merges all pages
        │
        ▼
combined_<user>_<ts>.pdf (1 file)
        │
        ▼
Browser opens PDF inline
        │
        ▼
User presses Ctrl+P → prints all 50
```

---

## Download All — How It Works

All generated PDFs are bundled into a single ZIP file:

```python
zipfile.ZipFile → documents_<user>_<ts>.zip
```

One click → one ZIP download containing all individual PDFs.

---

## Project Structure

```
docgen_v2/
├── app.py                  # Flask app + background sync startup
├── config.py               # All configuration in one place
├── database.py             # SQLite: users, templates, cache, revocation
├── auth.py                 # Password hashing, login, instant-logout decorator
├── gsheet_sync.py          # Google Sheets sync, usage control, revocation
├── excel_reader.py         # Pandas search with partial matching
├── template_engine.py      # {{Placeholder}} extraction and filling
├── generator.py            # Single doc, bulk gen, merge PDFs, ZIP
├── routes_auth.py          # /login /logout
├── routes_admin.py         # /admin/* blueprint
├── routes_user.py          # /user/* blueprint + JSON API
├── setup_demo.py           # One-time sample data bootstrap
├── requirements.txt
├── README.md
├── GOOGLE_SHEETS_SETUP.md
└── templates/
    ├── base.html, login.html
    ├── admin/ (dashboard, users, excel, templates, assign)
    └── user/  (dashboard, generate)
```

---

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `DOCGEN_DB` | `docgen_v2.db` | SQLite DB path |
| `DOCGEN_SECRET` | built-in | Flask session secret key |
| `GOOGLE_SHEET_ID` | — | Google Sheet ID for remote control |
| `GOOGLE_SHEET_NAME` | `Sheet1` | Tab name in the sheet |
| `GOOGLE_SA_KEY_FILE` | `service_account.json` | Service account key file |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | — | Service account JSON as string |
| `GOOGLE_SHEET_PUBLIC` | `0` | Set `1` for public CSV mode |
| `SYNC_INTERVAL_SEC` | `300` | Sync interval (seconds) |
