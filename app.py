"""
app.py — DocGen v2 Flask application factory.
Initialises DB (including new permissions tables), starts sync thread.
"""
import os
from datetime import timedelta
from flask import Flask, redirect, url_for, session as flask_session

import database as db
import auth as auth_module
import gsheet_sync as gs
import permissions as perm
from routes_auth  import auth_bp
from routes_admin import admin_bp
from routes_user  import user_bp
from config import SECRET_KEY, MAX_UPLOAD_MB, SESSION_LIFETIME_H


def create_app() -> Flask:
    app = Flask(__name__, template_folder="templates")
    app.secret_key = SECRET_KEY
    app.config["MAX_CONTENT_LENGTH"]         = MAX_UPLOAD_MB * 1024 * 1024
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=SESSION_LIFETIME_H)

    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(user_bp)

    @app.route("/")
    def index():
        if flask_session.get("role") == "admin":
            return redirect(url_for("admin_bp.dashboard"))
        if flask_session.get("user_id"):
            return redirect(url_for("user_bp.dashboard"))
        return redirect(url_for("auth_bp.login"))

    @app.before_request
    def check_revocation():
        from flask import request as req
        if flask_session.get("user_id") and flask_session.get("role") != "admin":
            uname = flask_session.get("username", "")
            if db.is_session_revoked(uname):
                from auth import logout_user
                from flask import flash
                logout_user()
                flash("Access revoked by admin.", "danger")
                return redirect(url_for("auth_bp.login"))

    return app


def bootstrap():
    db.init_db()
    perm.init_permissions_table()   # add permissions + user_excel tables
    auth_module.ensure_default_admin()
    gs.start_sync_thread()
    # Create storage root
    from pathlib import Path
    Path("storage").mkdir(exist_ok=True)


if __name__ == "__main__":
    bootstrap()
    app = create_app()
    print("\n" + "="*55)
    print("  DocGen v2 — Settings + Permissions Edition")
    print("="*55)
    print("  URL  : http://127.0.0.1:5000")
    print("  Admin: admin / admin123")
    print("="*55 + "\n")
    app.run(debug=False, host="0.0.0.0", port=5000)
