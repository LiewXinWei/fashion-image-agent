"""HVV Agent Studio API.

Layers (each only calls the one below it):
    api/v1/*        HTTP routes: parse requests, return responses
    services/*      business rules: validation, permissions, starting runs
    agents/*        the agent pipeline (brief -> prompt -> image -> review)
    repositories/*  SQLite reads/writes        clients/*  Ollama + Gemini

Run:  uvicorn app.main:app --host 0.0.0.0 --port 8000   (from the backend folder)
Docs: http://localhost:8000/docs
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .api.v1 import admin, auth, briefs, generations, images, meta, runs
from .config import settings
from .db import init_db

TAGS = [
    {"name": "Auth", "description": "Accounts and tokens. Click **Authorize** above and sign in to try the other endpoints."},
    {"name": "Briefs", "description": "Create briefs (text + images). Creating one starts the agents."},
    {"name": "Agent runs", "description": "Follow the agents step by step, and continue a paused run."},
    {"name": "Edits", "description": "Change a generated image: background, expression, outfit, lighting..."},
    {"name": "Images", "description": "Reference and generated image files."},
    {"name": "Admin", "description": "Admin only: every user's prompts and outputs."},
    {"name": "Meta", "description": "Health and public settings."},
]

app = FastAPI(
    title="HVV Agent Studio API",
    version=__version__,
    description="""Image generation with a team of agents that hand work to each other:

1. **Brief agent** organises the text and reference images
2. **Prompt agent** writes the prompt with local Qwen
3. **Image agent** generates the image with Gemini
4. **Review agent** checks the image against the brief (and can send it back once)

Edits use a second line-up: **Edit agent** (changes background, expression, outfit...) then **Review agent**.
""",
    openapi_tags=TAGS,
    docs_url="/docs",
    redoc_url="/redoc",
    swagger_ui_parameters={"persistAuthorization": True},
)

init_db()

if settings.cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,          # we use Bearer tokens, not cookies
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        max_age=600,
    )


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if not request.url.path.startswith(("/docs", "/redoc")):
        response.headers["X-Frame-Options"] = "DENY"
    return response


for module in (auth, briefs, runs, generations, images, admin, meta):
    app.include_router(module.router, prefix="/api/v1")


if settings.serve_frontend and settings.frontend_dir.is_dir():
    # Same files GitHub Pages serves. Mounted last so /api and /docs win.
    app.mount("/", StaticFiles(directory=settings.frontend_dir, html=True), name="frontend")
else:
    @app.get("/", include_in_schema=False)
    def index():
        return RedirectResponse("/docs")
