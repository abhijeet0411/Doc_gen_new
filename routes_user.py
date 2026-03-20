"""
routes_user.py — User Blueprint: dashboard, generate (single + bulk), download.

Key behaviours:
  • Instant-logout: every request checks session revocation
  • Usage quota: enforced before every generation
  • Bulk → merged PDF (Print All) + ZIP (Download All)
  • All output written to global OUTPUT_DIR (not per-user subdirs)
"""
import json, io, base64
from pathlib import Path
from flask import (Blueprint, render_template, request, redirect,
                   url_for, flash, jsonify, send_file, session)

import auth
import database as db
import excel_reader as er
import generator as gen
import gsheet_sync as gs
from config import OUTPUT_DIR

user_bp = Blueprint("user_bp", __name__, url_prefix="/user")


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _check_access():
    """Returns (allowed: bool, reason: str). Handles instant-logout side-effect."""
    uname = auth.get_username()
    if db.is_session_revoked(uname):
        auth.logout_user()
        return False, "redirect"
    acc = gs.check_user_access(uname)
    return acc["allowed"], acc["reason"]


# ─────────────────────────────────────────────────────────────────────────────
# Dashboard
# ─────────────────────────────────────────────────────────────────────────────

@user_bp.route("/")
@auth.login_required
def dashboard():
    uid   = session["user_id"]
    uname = session["username"]
    return render_template("user/dashboard.html",
        templates   = db.get_user_templates(uid),
        data_ready  = db.get_latest_excel() is not None,
        access      = gs.check_user_access(uname),
        sync_status = gs.get_sync_status(),
    )


# ─────────────────────────────────────────────────────────────────────────────
# Generate page
# ─────────────────────────────────────────────────────────────────────────────

@user_bp.route("/generate")
@auth.login_required
def generate():
    uid   = session["user_id"]
    uname = session["username"]
    return render_template("user/generate.html",
        templates   = db.get_user_templates(uid),
        data_ready  = db.get_latest_excel() is not None,
        access      = gs.check_user_access(uname),
        search_cols = er.get_search_cols(),
    )


# ─────────────────────────────────────────────────────────────────────────────
# API: Access check
# ─────────────────────────────────────────────────────────────────────────────

@user_bp.route("/api/access")
@auth.login_required
def api_access():
    return jsonify(gs.check_user_access(auth.get_username()))


# ─────────────────────────────────────────────────────────────────────────────
# API: Search
# ─────────────────────────────────────────────────────────────────────────────

@user_bp.route("/api/search")
@auth.login_required
def api_search():
    q       = request.args.get("q", "").strip()
    all_recs = request.args.get("all", "0") == "1"
    cols    = er.get_columns()

    if all_recs:
        results = er.get_all_records()
    elif q:
        results = er.search(q, max_results=100)
    else:
        results = []

    return jsonify({"results": results, "columns": cols, "total": len(results)})


# ─────────────────────────────────────────────────────────────────────────────
# API: Preview (single record)
# ─────────────────────────────────────────────────────────────────────────────

@user_bp.route("/api/preview", methods=["POST"])
@auth.login_required
def api_preview():
    uid  = session["user_id"]
    data = request.get_json(force=True)
    tid  = int(data.get("template_id", 0))
    row  = data.get("row_data", {})

    if tid not in db.get_assigned_template_ids(uid):
        return jsonify({"error": "Access denied to this template"}), 403

    images = gen.generate_preview(tid, row)
    if not images:
        return jsonify({"error": "Preview generation failed."})
    return jsonify({"images": images})


# ─────────────────────────────────────────────────────────────────────────────
# API: Generate (single OR bulk)
# ─────────────────────────────────────────────────────────────────────────────

@user_bp.route("/api/generate", methods=["POST"])
@auth.login_required
def api_generate():
    uid   = session["user_id"]
    uname = session["username"]

    # ── Access check (instant-logout) ────────────────────────────────────────
    allowed, reason = _check_access()
    if not allowed:
        if reason == "redirect":
            return jsonify({"error": "Access revoked by admin.", "redirect": "/login"}), 403
        return jsonify({"error": reason}), 403

    # ── Parse request ─────────────────────────────────────────────────────────
    data = request.get_json(force=True)
    tid  = int(data.get("template_id", 0))
    rows = data.get("rows", [])

    if not rows:
        return jsonify({"error": "No records provided"}), 400

    # ── Template access ───────────────────────────────────────────────────────
    if tid not in db.get_assigned_template_ids(uid):
        return jsonify({"error": "Access denied to this template"}), 403

    # ── Quota check ───────────────────────────────────────────────────────────
    access = gs.check_user_access(uname)
    if not access["allowed"]:
        return jsonify({"error": access["reason"]}), 403
    if len(rows) > access["remaining"]:
        return jsonify({
            "error": (f"Only {access['remaining']} documents remaining in your quota. "
                      f"You selected {len(rows)}.")
        }), 403

    # ─────────────────────────────────────────────────────────────────────────
    # SINGLE document
    # ─────────────────────────────────────────────────────────────────────────
    if len(rows) == 1:
        result = gen.generate_one(tid, rows[0])
        if result["error"]:
            return jsonify({"error": result["error"]}), 500

        # Log + increment counter
        db.log_generation(uname, tid, str(rows[0])[:100], result["pdf_path"] or "")
        gs.record_generation(uname, 1)

        # Build preview images from the actual generated PDF
        images = []
        pdf_path = result.get("pdf_path")
        if pdf_path and Path(pdf_path).exists():
            try:
                from pdf2image import convert_from_path
                imgs = convert_from_path(pdf_path, dpi=120, fmt="jpeg")
                for img in imgs:
                    buf = io.BytesIO()
                    img.save(buf, "JPEG", quality=82)
                    images.append("data:image/jpeg;base64," +
                                  base64.b64encode(buf.getvalue()).decode())
            except Exception:
                pass

        return jsonify({
            "mode":          "single",
            "docx_filename": Path(result["docx_path"]).name if result.get("docx_path") else None,
            "pdf_filename":  Path(result["pdf_path"]).name  if result.get("pdf_path")  else None,
            "images":        images,
            "count":         1,
        })

    # ─────────────────────────────────────────────────────────────────────────
    # BULK — generate, merge into one PDF (Print All), zip (Download All)
    # All output goes to OUTPUT_DIR (absolute path)
    # ─────────────────────────────────────────────────────────────────────────
    result = gen.generate_bulk(tid, rows, username=uname)

    # Log each generated doc + increment counter
    for pdf in result["pdf_paths"]:
        db.log_generation(uname, tid, "", pdf)
    gs.record_generation(uname, result["count"])

    return jsonify({
        "mode":          "bulk",
        "count":         result["count"],
        "errors":        result["errors"],
        "merged_pdf":    Path(result["merged_pdf"]).name  if result.get("merged_pdf") else None,
        "zip_filename":  Path(result["zip_path"]).name    if result.get("zip_path")   else None,
        "pdf_filenames": [Path(p).name for p in result["pdf_paths"]],
    })


# ─────────────────────────────────────────────────────────────────────────────
# File serving (download + inline)
# ─────────────────────────────────────────────────────────────────────────────

@user_bp.route("/download")
@auth.login_required
def download():
    filename = request.args.get("filename", "")
    inline   = request.args.get("inline", "0") == "1"

    # Security: block path traversal
    if not filename or ".." in filename or "/" in filename or "\\" in filename:
        return "Invalid filename.", 400

    p = Path(OUTPUT_DIR) / filename
    if not p.exists():
        return "File not found.", 404

    if filename.endswith(".zip"):
        mime = "application/zip"
    elif filename.endswith(".pdf"):
        mime = "application/pdf"
    else:
        mime = ("application/vnd.openxmlformats-officedocument"
                ".wordprocessingml.document")

    return send_file(str(p), mimetype=mime,
                     as_attachment=not inline,
                     download_name=filename)
