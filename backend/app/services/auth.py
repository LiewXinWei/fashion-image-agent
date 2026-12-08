"""Sign-up, sign-in, sign-out and password changes."""
import re

from .. import security
from ..repositories import users


def normalize_email(email):
    email = str(email or "").strip().lower()
    if len(email) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise ValueError("Enter a valid email address.")
    return email


def register(email, password, role="user"):
    if role not in ("user", "admin"):
        raise ValueError("Invalid role.")
    email = normalize_email(email)
    return users.create(email, security.hash_password(password), role)


def authenticate(email, password):
    try:
        email = normalize_email(email)
    except ValueError:
        return None
    row = users.by_email(email)
    if not row:
        security.burn_time(password)
        return None
    if not security.verify_password(password, row["password_hash"]):
        return None
    return {"id": row["id"], "email": row["email"], "role": row["role"]}


def issue_token(user):
    token, max_age = users.create_session(user["id"])
    return {"access_token": token, "token_type": "bearer", "expires_in": max_age, "user": user}


def change_password(user_id, current, new):
    row = users.by_id(user_id)
    if not row or not security.verify_password(current, row["password_hash"]):
        raise ValueError("Current password is incorrect.")
    users.set_password_hash(user_id, security.hash_password(new))  # also signs out every session
