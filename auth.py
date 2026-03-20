"""
auth.py — Authentication: password hashing, login/logout, decorators.
"""
import hashlib, secrets, functools
from flask import session, redirect, url_for, flash
import database as db


def hash_password(plain: str) -> str:
    salt   = secrets.token_hex(16)
    digest = hashlib.sha256(f"{salt}{plain}".encode()).hexdigest()
    return f"{salt}${digest}"


def verify_password(plain: str, stored: str) -> bool:
    try:
        salt, digest = stored.split("$", 1)
        expected = hashlib.sha256(f"{salt}{plain}".encode()).hexdigest()
        return secrets.compare_digest(expected, digest)
    except Exception:
        return False


def login_user(username: str, password: str):
    user = db.get_user(username)
    if user and verify_password(password, user["password"]):
        session.clear()
        session.permanent = True
        session["user_id"]  = user["id"]
        session["username"] = user["username"]
        session["role"]     = user["role"]
        db.clear_revocation(username)
        return user
    return None


def logout_user():
    session.clear()


def current_user():
    if "user_id" in session:
        return {"id": session["user_id"], "username": session["username"], "role": session["role"]}
    return None


def is_admin()     -> bool: return session.get("role") == "admin"
def is_logged_in() -> bool: return "user_id" in session
def get_username() -> str:  return session.get("username", "")


def ensure_default_admin():
    if not db.get_user("admin"):
        db.create_user("admin", hash_password("admin123"), role="admin")
        print("[AUTH] Default admin created: admin / admin123")


# ─── Decorators ───────────────────────────────────────────────────────────────
def login_required(f):
    @functools.wraps(f)
    def deco(*args, **kwargs):
        if not is_logged_in():
            flash("Please log in.", "warning")
            return redirect(url_for("auth_bp.login"))
        # Check session revocation (instant logout)
        uname = get_username()
        if db.is_session_revoked(uname):
            logout_user()
            flash("Access revoked by admin.", "danger")
            return redirect(url_for("auth_bp.login"))
        return f(*args, **kwargs)
    return deco


def admin_required(f):
    @functools.wraps(f)
    def deco(*args, **kwargs):
        if not is_logged_in():
            flash("Please log in.", "warning")
            return redirect(url_for("auth_bp.login"))
        if not is_admin():
            flash("Admin access required.", "danger")
            return redirect(url_for("user_bp.dashboard"))
        return f(*args, **kwargs)
    return deco
