"""Password hashing, session tokens and signed image links."""
import hashlib
import hmac
import secrets
import time

from .config import settings

ITERATIONS = 600_000


def hash_password(password):
    if not 12 <= len(password or "") <= 1024:
        raise ValueError("Password must contain 12 to 1024 characters.")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password, encoded):
    try:
        scheme, iterations, salt, expected = encoded.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        actual = hashlib.pbkdf2_hmac("sha256", str(password).encode(), bytes.fromhex(salt), int(iterations))
        return hmac.compare_digest(actual, bytes.fromhex(expected))
    except (ValueError, TypeError, AttributeError):
        return False


_dummy = None


def burn_time(password):
    """Same cost as a real check, so unknown emails can't be found by timing."""
    global _dummy
    _dummy = _dummy or hash_password("x" * 16)
    verify_password(password, _dummy)


def new_token():
    return secrets.token_urlsafe(32)


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _sign(kind, image_id, expires):
    msg = f"{kind}:{image_id}:{expires}".encode()
    return hmac.new(settings.secret_key, msg, hashlib.sha256).hexdigest()[:32]


def signed_image_path(kind, image_id):
    """Relative URL an <img> tag can load without an Authorization header.
    Only handed out after the caller has been allowed to see the brief."""
    expires = int(time.time()) + settings.image_url_hours * 3600
    # Round so the same image gets the same URL for a while (browser cache friendly).
    expires -= expires % 600
    return f"/api/v1/images/{kind}/{image_id}?exp={expires}&sig={_sign(kind, image_id, expires)}"


def check_image_signature(kind, image_id, exp, sig):
    try:
        expires = int(exp)
    except (TypeError, ValueError):
        return False
    if expires < time.time():
        return False
    return hmac.compare_digest(_sign(kind, image_id, expires), str(sig or ""))
