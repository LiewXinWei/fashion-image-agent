"""Users and login sessions."""
import sqlite3
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from .. import security
from ..config import settings
from ..db import connect, now


def create(email, password_hash, role="user"):
    user_id = str(uuid4())
    try:
        with connect() as db:
            db.execute("INSERT INTO users (id,email,password_hash,role,created_at) VALUES (?,?,?,?,?)",
                       (user_id, email, password_hash, role, now()))
    except sqlite3.IntegrityError as error:
        if role == "admin":
            raise ValueError("Email already registered, or an admin already exists.") from error
        raise ValueError("That email is already registered.") from error
    return {"id": user_id, "email": email, "role": role}


def by_email(email):
    with connect() as db:
        row = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    return dict(row) if row else None


def by_id(user_id):
    with connect() as db:
        row = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    return dict(row) if row else None


def set_password_hash(user_id, password_hash):
    with connect() as db:
        db.execute("UPDATE users SET password_hash=? WHERE id=?", (password_hash, user_id))
        db.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))


def create_session(user_id):
    token = security.new_token()
    expires = datetime.now(timezone.utc) + timedelta(days=settings.session_days)
    with connect() as db:
        db.execute("INSERT INTO sessions VALUES (?,?,?,?)",
                   (security.token_hash(token), user_id, now(), expires.isoformat(timespec="seconds")))
        db.execute("UPDATE users SET last_login_at=? WHERE id=?", (now(), user_id))
    return token, settings.session_days * 86400


def user_for_token(token):
    if not token:
        return None
    with connect() as db:
        row = db.execute("""
            SELECT u.id, u.email, u.role FROM sessions s JOIN users u ON u.id=s.user_id
            WHERE s.token_hash=? AND s.expires_at > ?""", (security.token_hash(token), now())).fetchone()
    return dict(row) if row else None


def delete_session(token):
    if token:
        with connect() as db:
            db.execute("DELETE FROM sessions WHERE token_hash=?", (security.token_hash(token),))


def all_with_counts():
    with connect() as db:
        return [dict(r) for r in db.execute("""
            SELECT u.id, u.email, u.role, u.created_at, u.last_login_at,
                (SELECT COUNT(*) FROM briefs b WHERE b.user_id=u.id) AS briefs,
                (SELECT COUNT(*) FROM generations g WHERE g.user_id=u.id) AS generations
            FROM users u ORDER BY u.created_at DESC""")]
