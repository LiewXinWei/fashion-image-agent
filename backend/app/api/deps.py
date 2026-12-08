"""Shared route dependencies: who is calling, and are they allowed."""
import time
from collections import defaultdict, deque

from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer

from ..repositories import users

# tokenUrl powers the "Authorize" button in Swagger UI (email goes in the username box).
oauth2 = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token", auto_error=False)


def current_user(token: str = Depends(oauth2)):
    user = users.user_for_token(token)
    if not user:
        raise HTTPException(401, "Please sign in.", headers={"WWW-Authenticate": "Bearer"})
    return user


def admin_user(user=Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Admin access required.")
    return user


# Simple in-memory limiter for sign-in attempts (per server worker).
_attempts = defaultdict(deque)


def throttle(key, limit=8, window=600):
    q = _attempts[key]
    cutoff = time.time() - window
    while q and q[0] < cutoff:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "Too many attempts. Try again in a few minutes.")
    return q


def clear_throttle(key):
    _attempts.pop(key, None)
