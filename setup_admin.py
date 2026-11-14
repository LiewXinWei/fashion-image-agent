"""Create the single admin account. Run once: python setup_admin.py"""
from getpass import getpass

from db import create_user, init_db

init_db()
email = input("Admin email: ").strip()
password = getpass("Admin password (12+ characters): ")
confirm = getpass("Confirm password: ")

if password != confirm:
    raise SystemExit("Passwords do not match. No account created.")

try:
    user = create_user(email, password, "admin")
    print(f"Admin created: {user['email']}")
except ValueError as error:
    raise SystemExit(str(error)) from error
