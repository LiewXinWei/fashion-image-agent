"""Create the single admin account. Run once from the backend folder: python setup_admin.py"""
from getpass import getpass

from app.db import init_db
from app.services.auth import register

init_db()
email = input("Admin email: ").strip()
password = getpass("Admin password (12+ characters): ")
if password != getpass("Confirm password: "):
    raise SystemExit("Passwords do not match. No account created.")
try:
    print(f"Admin created: {register(email, password, 'admin')['email']}")
except ValueError as error:
    raise SystemExit(str(error)) from error
