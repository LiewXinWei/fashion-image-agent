"""Agent Studio web server. Run: uvicorn server:app --host 0.0.0.0 --port 8000"""
import json
import os
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import List, Optional

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel  # noqa: E402
from starlette.concurrency import run_in_threadpool  # noqa: E402

import ai  # noqa: E402
import db  # noqa: E402

COOKIE = "studio_session"
COOKIE_SECURE = os.getenv("STUDIO_COOKIE_SECURE", "false").lower() == "true"
ALLOW_SIGNUP = os.getenv("STUDIO_ALLOW_SIGNUP", "true").lower() == "true"
STATIC = Path(__file__).resolve().parent / "static"
ASPECTS = {"1:1", "4:5", "3:4", "9:16", "16:9"}

app = FastAPI(title="Agent Studio", docs_url=None, redoc_url=None, openapi_url=None)
db.init_db()


# ---------- Security plumbing ----------

@app.middleware("http")
async def guard(request: Request, call_next):
    # State-changing API calls must carry a custom header. Browsers won't send it
    # cross-site without a CORS preflight (which we never allow), so this blocks CSRF.
    if request.url.path.startswith("/api/") and request.method not in ("GET", "HEAD", "OPTIONS"):
        if request.headers.get("x-studio") != "1":
            return JSONResponse({"detail": "Missing request header."}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' blob: data:; style-src 'self' https://fonts.googleapis.com; "
        "font-src https://fonts.gstatic.com; script-src 'self'; frame-ancestors 'none'"
    )
    return response


_failures = defaultdict(deque)


def _throttle(key, limit=8, window=600):
    q = _failures[key]
    cutoff = time.time() - window
    while q and q[0] < cutoff:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "Too many attempts. Try again in a few minutes.")
    return q


def current_user(request: Request):
    user = db.user_for_session(request.cookies.get(COOKIE))
    if not user:
        raise HTTPException(401, "Please sign in.")
    return user


def admin_user(user=Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Admin access required.")
    return user


def _set_session(response, user_id):
    token, max_age = db.create_session(user_id)
    response.set_cookie(COOKIE, token, max_age=max_age, httponly=True, samesite="lax",
                        secure=COOKIE_SECURE, path="/")


# ---------- Auth ----------

class Credentials(BaseModel):
    email: str
    password: str


class PasswordChange(BaseModel):
    current_password: str
    new_password: str


@app.get("/api/config")
def config():
    return {"allow_signup": ALLOW_SIGNUP, "max_references": ai.MAX_REFERENCES,
            "max_per_field": ai.MAX_PER_FIELD,
            "max_upload_mb": ai.MAX_UPLOAD_MB, "image_model": ai.GEMINI_IMAGE_MODEL,
            "refine_model": ai.OLLAMA_MODEL}


@app.post("/api/auth/register")
def register(body: Credentials, request: Request, response: Response):
    if not ALLOW_SIGNUP:
        raise HTTPException(403, "Sign-up is disabled. Ask the admin for an account.")
    _throttle(f"reg:{request.client.host}", limit=10, window=3600).append(time.time())
    try:
        user = db.create_user(body.email, body.password)
    except ValueError as error:
        raise HTTPException(400, str(error))
    _set_session(response, user["id"])
    return user


@app.post("/api/auth/login")
def login(body: Credentials, request: Request, response: Response):
    key = f"login:{request.client.host}:{body.email.strip().lower()}"
    attempts = _throttle(key)
    user = db.authenticate(body.email, body.password)
    if not user:
        attempts.append(time.time())
        raise HTTPException(401, "Email or password is incorrect.")
    _failures.pop(key, None)
    _set_session(response, user["id"])
    return user


@app.post("/api/auth/logout")
def logout(request: Request, response: Response):
    db.delete_session(request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@app.get("/api/auth/me")
def me(user=Depends(current_user)):
    return user


@app.post("/api/auth/password")
def password(body: PasswordChange, response: Response, user=Depends(current_user)):
    try:
        db.change_password(user["id"], body.current_password, body.new_password)
    except ValueError as error:
        raise HTTPException(400, str(error))
    _set_session(response, user["id"])  # other sessions were signed out
    return {"ok": True}


# ---------- Briefs ----------

DETAIL_LIMITS = {"location": 120, "mood": 120, "model_notes": 150, "pose": 120,
                 "lighting": 120, "clothing_requirements": 500, "avoid": 250}


@app.post("/api/briefs")
async def create_brief(
    prompt: str = Form(...),
    details: str = Form("{}"),
    refine: bool = Form(True),
    notes: str = Form("[]"),
    fields: str = Form("[]"),
    images: Optional[List[UploadFile]] = File(None),
    user=Depends(current_user),
):
    original = ai.clean_text(prompt)
    if not original:
        raise HTTPException(400, "Please describe the image you want.")
    if len(original) > 4000:
        raise HTTPException(400, "Prompt is too long (4000 characters max).")
    try:
        raw = json.loads(details)
        note_list = json.loads(notes)
        field_list = json.loads(fields)
        assert isinstance(raw, dict) and isinstance(note_list, list) and isinstance(field_list, list)
    except (ValueError, AssertionError):
        raise HTTPException(400, "Malformed form data.")

    clean = {k: ai.clean_text(raw.get(k))[:n] for k, n in DETAIL_LIMITS.items()}
    aspect = ai.clean_text(raw.get("aspect_ratio"))
    clean["aspect_ratio"] = aspect if aspect in ASPECTS else None

    uploads = [f for f in (images or []) if f.filename]
    if len(uploads) > ai.MAX_REFERENCES:
        raise HTTPException(400, f"Up to {ai.MAX_REFERENCES} reference images.")
    per_field = {}
    processed = []
    for i, upload in enumerate(uploads):
        field = field_list[i] if i < len(field_list) and isinstance(field_list[i], str) else ""
        if field not in ai.FIELD_LABELS:
            raise HTTPException(400, "Unknown image field.")
        per_field[field] = per_field.get(field, 0) + 1
        if field and per_field[field] > ai.MAX_PER_FIELD:
            raise HTTPException(400, f"Up to {ai.MAX_PER_FIELD} images for {ai.FIELD_LABELS[field]}.")
        data = await upload.read(ai.MAX_UPLOAD_MB * 1024 * 1024 + 1)
        try:
            item = ai.process_reference(data, upload.filename)
        except ValueError as error:
            raise HTTPException(400, str(error))
        item["note"] = ai.clean_text(note_list[i] if i < len(note_list) else "")[:200]
        item["field"] = field
        processed.append(item)
    # Number general references first, then field images in form order.
    order = list(ai.FIELD_LABELS)
    processed.sort(key=lambda p: order.index(p["field"]))

    # Qwen and disk writes block, so run them in a worker thread.
    return await run_in_threadpool(_finish_brief, user, original, clean, refine, processed)


def _finish_brief(user, original, details, refine, processed):
    warning, status, model, duration = None, "prompt_refined", ai.OLLAMA_MODEL, 0
    if refine:
        try:
            refined, duration = ai.refine_prompt(original, details)
        except (ValueError, RuntimeError) as error:
            refined = ai.compose_prompt(original, details)
            status, warning = "refine_failed", f"{error} Your fields were combined into a prompt instead; edit it before generating."
    else:
        refined, status, model = ai.compose_prompt(original, details), "prompt_composed", "none"

    brief_id = db.save_brief(user["id"], original, details, refined, model, duration, status)
    for position, item in enumerate(processed):
        db.save_reference(user["id"], brief_id, position, item)
    return {"brief": db.get_brief(user["id"], brief_id), "warning": warning}


@app.get("/api/briefs")
def my_briefs(q: str = "", limit: int = 30, offset: int = 0, user=Depends(current_user)):
    items, total = db.list_briefs(user["id"], q.strip()[:100], min(max(limit, 1), 100), max(offset, 0))
    return {"items": items, "total": total}


@app.get("/api/briefs/{brief_id}")
def one_brief(brief_id: str, user=Depends(current_user)):
    item = db.get_brief(user["id"], brief_id, as_admin=user["role"] == "admin")
    if not item:
        raise HTTPException(404, "Brief not found.")
    return item


class PromptEdit(BaseModel):
    refined_prompt: str


@app.patch("/api/briefs/{brief_id}")
def edit(brief_id: str, body: PromptEdit, user=Depends(current_user)):
    text = body.refined_prompt.strip()
    if not text or len(text) > 4000:
        raise HTTPException(400, "Prompt must be 1–4000 characters.")
    if not db.edit_brief(user["id"], brief_id, text):
        raise HTTPException(404, "Brief not found.")
    return db.get_brief(user["id"], brief_id)


class GenerateRequest(BaseModel):
    prompt: Optional[str] = None
    aspect_ratio: Optional[str] = None
    use_references: bool = True


@app.post("/api/briefs/{brief_id}/generate")
def generate(brief_id: str, body: GenerateRequest, user=Depends(current_user)):
    brief = db.get_brief(user["id"], brief_id)
    if not brief:
        raise HTTPException(404, "Brief not found.")
    prompt = (body.prompt or brief["refined_prompt"]).strip()
    if not prompt or len(prompt) > 4000:
        raise HTTPException(400, "Prompt must be 1–4000 characters.")
    if prompt != brief["refined_prompt"]:
        db.edit_brief(user["id"], brief_id, prompt)
    ratio = body.aspect_ratio or brief["creative_direction"].get("aspect_ratio") or "1:1"
    if ratio not in ASPECTS:
        raise HTTPException(400, "Unsupported aspect ratio.")
    refs = db.reference_files(brief_id) if body.use_references else []

    started = time.perf_counter()
    try:
        data, duration = ai.generate_image(prompt, ratio, refs)
        gen_id = db.save_generation(user["id"], brief_id, ai.GEMINI_IMAGE_MODEL, ratio, prompt,
                                    "success", duration, image_bytes=data, reference_count=len(refs))
        db.mark_generated(user["id"], brief_id)
        return {"generation_id": gen_id, "brief": db.get_brief(user["id"], brief_id)}
    except Exception as error:  # noqa: BLE001 – any SDK failure is logged and shown
        duration = round((time.perf_counter() - started) * 1000)
        db.save_generation(user["id"], brief_id, ai.GEMINI_IMAGE_MODEL, ratio, prompt,
                           "failed", duration, error=str(error), reference_count=len(refs))
        raise HTTPException(502, f"Image generation failed: {error}")


# ---------- Images ----------

@app.get("/api/images/{kind}/{image_id}")
def image(kind: str, image_id: str, download: bool = False, user=Depends(current_user)):
    if kind not in ("ref", "gen"):
        raise HTTPException(404)
    path, mime = db.image_path(kind, image_id, user)
    if not path:
        raise HTTPException(404, "Image not found.")
    headers = {"Cache-Control": "private, max-age=86400"}
    if download:
        return FileResponse(path, media_type=mime, filename=f"image_{image_id[:8]}{path.suffix}", headers=headers)
    return FileResponse(path, media_type=mime, headers=headers)


# ---------- Admin ----------

@app.get("/api/admin/overview")
def admin_overview(admin=Depends(admin_user)):
    stats, users = db.admin_stats()
    return {"stats": stats, "users": users}


@app.get("/api/admin/briefs")
def admin_briefs(user_id: str = "", q: str = "", limit: int = 30, offset: int = 0, admin=Depends(admin_user)):
    items, total = db.list_briefs(user_id or None, q.strip()[:100], min(max(limit, 1), 100), max(offset, 0))
    return {"items": items, "total": total}


# ---------- Frontend ----------

app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})
