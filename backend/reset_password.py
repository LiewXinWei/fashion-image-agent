"""Set a new password for any account (e.g. a forgotten admin password). Run from the backend folder."""
from getpass import getpass

from app.db import init_db
from app.repositories import users
from app.security import hash_password
from app.services.auth import normalize_email

init_db()
email = normalize_email(input("Account email: "))
user = users.by_email(email)
if not user:
    raise SystemExit("No account with that email. Accounts: " + ", ".join(u["email"] for u in users.all_with_counts()))
password = getpass("New password (12+ characters): ")
if password != getpass("Confirm password: "):
    raise SystemExit("Passwords do not match.")
users.set_password_hash(user["id"], hash_password(password))
print(f"Password reset for {email} ({user['role']}). They are signed out everywhere.")
