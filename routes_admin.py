"""routes_admin.py — Full admin blueprint."""
import os, json
from pathlib import Path
from flask import (Blueprint, render_template, request, redirect,
                   url_for, flash, send_file, jsonify)
from werkzeug.utils import secure_filename

import auth
import database as db
import excel_reader as er
import template_engine as te
import generator as gen
import gsheet_sync as gs
from config import UPLOAD_DIR, TEMPLATE_DIR

admin_bp = Blueprint("admin_bp", __name__, url_prefix="/admin")
_EXCEL_EXT = {".xlsx", ".xls"}
_DOCX_EXT  = {".docx"}


def _ext(fn): return Path(fn).suffix.lower()


# ── Dashboard ────────────────────────────────────────────────────────────────
@admin_bp.route("/")
@auth.admin_required
def dashboard():
    users   = db.get_all_users()
    tmpls   = db.get_all_templates()
    outputs = gen.list_outputs()
    excel   = db.get_latest_excel()
    assigned     = {u["id"]: len(db.get_assigned_template_ids(u["id"])) for u in users}
    gsheet_rows  = {u["username"]: db.get_gsheet_row(u["username"]) for u in users}
    return render_template("admin/dashboard.html",
        stats={"users": len(users), "templates": len(tmpls),
               "outputs": len(outputs), "excel": 1 if excel else 0},
        users=users, assigned=assigned, outputs=outputs[:10],
        gsheet_rows=gsheet_rows,
        sync_status=gs.get_sync_status())


# ── Manual sync trigger ───────────────────────────────────────────────────────
@admin_bp.route("/sync", methods=["POST"])
@auth.admin_required
def manual_sync():
    ok = gs.sync_once()
    flash(("Google Sheet synced successfully." if ok else
           "Sync failed — using cached data. Check Sheet ID and credentials."),
          "success" if ok else "warning")
    return redirect(url_for("admin_bp.dashboard"))


# ── User management ───────────────────────────────────────────────────────────
@admin_bp.route("/users")
@auth.admin_required
def users():
    all_users   = db.get_all_users()
    all_tmpls   = db.get_all_templates()
    tmpl_map    = {u["id"]: [t["template_name"] for t in all_tmpls
                             if t["id"] in db.get_assigned_template_ids(u["id"])]
                  for u in all_users}
    gsheet_rows = {u["username"]: db.get_gsheet_row(u["username"]) for u in all_users}
    perm_map    = {u["id"]: db.get_user_permissions(u["id"]) for u in all_users}
    return render_template("admin/users.html",
        users=all_users, templates=all_tmpls,
        tmpl_map=tmpl_map, gsheet_rows=gsheet_rows, perm_map=perm_map)


@admin_bp.route("/users/create", methods=["POST"])
@auth.admin_required
def create_user():
    uname = request.form.get("username", "").strip()
    pw    = request.form.get("password", "")
    role  = request.form.get("role", "user")
    if not uname or not pw:
        flash("Username and password required.", "danger")
    elif db.get_user(uname):
        flash(f"Username '{uname}' already exists.", "danger")
    else:
        db.create_user(uname, auth.hash_password(pw), role)
        flash(f"User '{uname}' created.", "success")
    return redirect(url_for("admin_bp.users"))


@admin_bp.route("/users/<int:uid>/delete", methods=["POST"])
@auth.admin_required
def delete_user(uid):
    u = db.get_user_by_id(uid)
    if u and u["username"] == auth.get_username():
        flash("Cannot delete your own account.", "danger")
    elif u:
        db.delete_user(uid)
        flash(f"User '{u['username']}' deleted.", "success")
    return redirect(url_for("admin_bp.users"))


@admin_bp.route("/users/reset-pw", methods=["POST"])
@auth.admin_required
def reset_password():
    uid = int(request.form.get("user_id", 0))
    pw  = request.form.get("new_password", "")
    if len(pw) < 6:
        flash("Password must be at least 6 characters.", "danger")
    else:
        db.update_password(uid, auth.hash_password(pw))
        flash("Password updated.", "success")
    return redirect(url_for("admin_bp.users"))


@admin_bp.route("/users/<int:uid>/revoke", methods=["POST"])
@auth.admin_required
def revoke_user(uid):
    u = db.get_user_by_id(uid)
    if u:
        db.revoke_session(u["username"])
        flash(f"Session revoked for '{u['username']}'.", "warning")
    return redirect(url_for("admin_bp.users"))


# ── Excel data ────────────────────────────────────────────────────────────────
@admin_bp.route("/excel", methods=["GET", "POST"])
@auth.admin_required
def excel():
    if request.method == "POST":
        f     = request.files.get("excel_file")
        sheet = request.form.get("sheet_name", "Sheet1").strip() or "Sheet1"
        if not f or not f.filename:
            flash("No file selected.", "danger")
        elif _ext(f.filename) not in _EXCEL_EXT:
            flash("Only .xlsx/.xls files accepted.", "danger")
        else:
            fname = secure_filename(f.filename)
            dest  = str(Path(UPLOAD_DIR) / fname)
            f.save(dest)
            er.invalidate()
            db.save_excel(fname, dest, sheet)
            flash(f"'{fname}' uploaded ({sheet}).", "success")
        return redirect(url_for("admin_bp.excel"))

    rec     = db.get_latest_excel()
    cols    = er.get_columns()
    df      = er.load_df()
    preview = df.head(5).to_dict(orient="records") if df is not None else []
    total   = len(df) if df is not None else 0
    return render_template("admin/excel.html",
        excel_record=rec, columns=cols,
        preview=preview, total_rows=total, history=db.get_all_excel())


# ── Templates ────────────────────────────────────────────────────────────────
@admin_bp.route("/templates", methods=["GET"])
@auth.admin_required
def templates():
    tmpls = db.get_all_templates()
    cols  = er.get_columns()
    phs   = {}
    mps   = {}
    for t in tmpls:
        try:
            phs[t["id"]] = te.extract_placeholders(t["file_path"]) if Path(t["file_path"]).exists() else []
        except Exception:
            phs[t["id"]] = []
        mps[t["id"]] = te.load_mapping(t["config_json"])
    return render_template("admin/templates.html",
        templates=tmpls, excel_columns=cols, placeholders=phs, mapping=mps)


@admin_bp.route("/templates/upload", methods=["POST"])
@auth.admin_required
def upload_template():
    name = request.form.get("template_name", "").strip()
    f    = request.files.get("template_file")
    if not name or not f or not f.filename:
        flash("Name and file required.", "danger")
    elif _ext(f.filename) not in _DOCX_EXT:
        flash("Only .docx files supported.", "danger")
    else:
        fname = secure_filename(f.filename)
        dest  = str(Path(TEMPLATE_DIR) / fname)
        f.save(dest)
        db.create_template(name, dest, "docx")
        flash(f"Template '{name}' uploaded.", "success")
    return redirect(url_for("admin_bp.templates"))


@admin_bp.route("/templates/<int:tid>/mapping", methods=["POST"])
@auth.admin_required
def save_mapping(tid):
    new_map = {k[4:]: v for k, v in request.form.items() if k.startswith("map_") and v}
    db.update_template_config(tid, te.build_config(new_map))
    t = db.get_template(tid)
    flash(f"Mapping saved for '{t['template_name'] if t else tid}'.", "success")
    return redirect(url_for("admin_bp.templates"))


@admin_bp.route("/templates/<int:tid>/delete", methods=["POST"])
@auth.admin_required
def delete_template(tid):
    db.delete_template(tid)
    flash("Template deleted.", "success")
    return redirect(url_for("admin_bp.templates"))


# ── Assign templates ──────────────────────────────────────────────────────────
@admin_bp.route("/assign")
@auth.admin_required
def assign():
    users_list = db.get_all_users()
    tmpls      = db.get_all_templates()
    assigned   = {u["id"]: list(db.get_assigned_template_ids(u["id"])) for u in users_list}
    return render_template("admin/assign.html",
        users=users_list, templates=tmpls, assignments=assigned)


@admin_bp.route("/assign/<int:uid>", methods=["POST"])
@auth.admin_required
def save_assign(uid):
    submitted = {int(x) for x in request.form.getlist("template_ids")}
    current   = db.get_assigned_template_ids(uid)
    for tid in submitted - current: db.assign_template(uid, tid)
    for tid in current - submitted: db.revoke_template(uid, tid)
    u = db.get_user_by_id(uid)
    flash(f"Assignments updated for '{u['username'] if u else uid}'.", "success")
    return redirect(url_for("admin_bp.assign"))


# ── File download ─────────────────────────────────────────────────────────────
@admin_bp.route("/download/<filename>")
@auth.admin_required
def download(filename):
    safe = secure_filename(filename)
    p    = Path("output") / safe
    if not p.exists():
        flash("File not found.", "danger")
        return redirect(url_for("admin_bp.dashboard"))
    return send_file(str(p), as_attachment=True)


# ── Sync status API ───────────────────────────────────────────────────────────
@admin_bp.route("/api/sync-status")
@auth.admin_required
def sync_status_api():
    return jsonify(gs.get_sync_status())


# ── User Permissions (new v2.1) ───────────────────────────────────────────────

@admin_bp.route("/users/<int:uid>/permissions", methods=["POST"])
@auth.admin_required
def set_permissions(uid: int):
    allow_upload  = "allow_upload"  in request.form
    allow_tmpl    = "allow_tmpl_select"  in request.form
    allow_mapping = "allow_mapping_edit" in request.form
    db.set_user_permissions(uid, allow_upload, allow_tmpl, allow_mapping)
    u = db.get_user_by_id(uid)
    flash(f"Permissions updated for '{u['username'] if u else uid}'.", "success")
    return redirect(url_for("admin_bp.users"))


# ── Admin upload Excel for specific user ─────────────────────────────────────

@admin_bp.route("/users/<int:uid>/upload-excel", methods=["POST"])
@auth.admin_required
def admin_upload_user_excel(uid: int):
    import user_storage as us
    import user_excel_reader as uer
    u = db.get_user_by_id(uid)
    if not u:
        flash("User not found.", "danger")
        return redirect(url_for("admin_bp.users"))

    f     = request.files.get("excel_file")
    sheet = request.form.get("sheet_name", "Sheet1").strip() or "Sheet1"

    if not f or not f.filename:
        flash("No file selected.", "danger")
    else:
        try:
            saved = us.save_excel(u["username"], f.read(), f.filename)
            uer.invalidate_user_cache(u["username"])
            db.save_user_excel(uid, f.filename, str(saved), sheet)
            flash(f"Excel uploaded for user '{u['username']}'.", "success")
        except Exception as e:
            flash(f"Upload failed: {e}", "danger")

    return redirect(url_for("admin_bp.users"))


# ── User Permissions Management ───────────────────────────────────────────────

@admin_bp.route("/users/<int:uid>/permissions", methods=["POST"])
@auth.admin_required
def set_user_permissions(uid):
    import permissions as perm
    perm.set_permissions(
        uid,
        allow_excel_upload    = "allow_excel_upload"    in request.form,
        allow_template_select = "allow_template_select" in request.form,
        allow_mapping_edit    = "allow_mapping_edit"    in request.form,
    )
    u = db.get_user_by_id(uid)
    flash(f"Permissions updated for '{u['username'] if u else uid}'.", "success")
    return redirect(url_for("admin_bp.users"))


@admin_bp.route("/users/<int:uid>/permissions/toggle", methods=["POST"])
@auth.admin_required
def toggle_permission(uid):
    import permissions as perm
    perm_name = request.form.get("perm_name", "")
    try:
        new_val = perm.toggle_permission(uid, perm_name)
        return jsonify({"ok": True, "new_value": new_val})
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400


@admin_bp.route("/api/storage-summary")
@auth.admin_required
def storage_summary():
    import user_storage as us
    return jsonify(us.get_all_user_storage_summary())
