"""routes_auth.py — /login, /logout"""
from flask import Blueprint, render_template, request, redirect, url_for, flash
import auth, database as db

auth_bp = Blueprint("auth_bp", __name__)

@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if auth.is_logged_in():
        return redirect(url_for("admin_bp.dashboard") if auth.is_admin() else url_for("user_bp.dashboard"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user     = auth.login_user(username, password)
        if user:
            return redirect(url_for("admin_bp.dashboard") if user["role"] == "admin" else url_for("user_bp.dashboard"))
        flash("Invalid username or password.", "danger")
    return render_template("login.html")

@auth_bp.route("/logout")
def logout():
    auth.logout_user()
    flash("Logged out successfully.", "info")
    return redirect(url_for("auth_bp.login"))
