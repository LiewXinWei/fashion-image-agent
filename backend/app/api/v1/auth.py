import time

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordRequestForm

from ...config import settings
from ...repositories import users
from ...schemas import Credentials, Ok, PasswordChange, Token, User
from ...services import auth
from ..deps import clear_throttle, current_user, oauth2, throttle

router = APIRouter(prefix="/auth", tags=["Auth"])


def _login(email, password, request):
    key = f"login:{request.client.host}:{str(email).strip().lower()}"
    attempts = throttle(key)
    user = auth.authenticate(email, password)
    if not user:
        attempts.append(time.time())
        raise HTTPException(401, "Email or password is incorrect.")
    clear_throttle(key)
    return auth.issue_token(user)


@router.post("/register", response_model=Token, summary="Create an account and get a token")
def register(body: Credentials, request: Request):
    if not settings.allow_signup:
        raise HTTPException(403, "Sign-up is disabled. Ask the admin for an account.")
    throttle(f"reg:{request.client.host}", limit=10, window=3600).append(time.time())
    try:
        user = auth.register(body.email, body.password)
    except ValueError as error:
        raise HTTPException(400, str(error))
    return auth.issue_token(user)


@router.post("/login", response_model=Token, summary="Sign in with email + password (JSON)")
def login(body: Credentials, request: Request):
    return _login(body.email, body.password, request)


@router.post("/token", response_model=Token, summary="Sign in (form). Used by Swagger's Authorize button")
def token(request: Request, form: OAuth2PasswordRequestForm = Depends()):
    return _login(form.username, form.password, request)


@router.post("/logout", response_model=Ok, summary="Sign out this token")
def logout(token: str = Depends(oauth2)):
    users.delete_session(token)
    return Ok()


@router.get("/me", response_model=User, summary="Who am I")
def me(user=Depends(current_user)):
    return user


@router.post("/password", response_model=Token, summary="Change password (signs out other sessions)")
def password(body: PasswordChange, user=Depends(current_user)):
    try:
        auth.change_password(user["id"], body.current_password, body.new_password)
    except ValueError as error:
        raise HTTPException(400, str(error))
    return auth.issue_token(user)
