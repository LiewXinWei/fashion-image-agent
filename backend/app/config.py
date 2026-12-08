"""All settings come from environment variables (or backend/.env)."""
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")


def _bool(name, default):
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def _int(name, default):
    return int(os.getenv(name, str(default)))


class Settings:
    data_dir = Path(os.getenv("STUDIO_DATA_DIR", BACKEND_DIR / "data"))
    frontend_dir = Path(os.getenv("STUDIO_FRONTEND_DIR", BACKEND_DIR.parent / "frontend"))

    # AI
    gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_image_model = os.getenv("GEMINI_IMAGE_MODEL", "gemini-3.1-flash-image")
    gemini_review_model = os.getenv("GEMINI_REVIEW_MODEL", "gemini-3.5-flash")
    gemini_text_model = os.getenv("GEMINI_TEXT_MODEL", os.getenv("GEMINI_REVIEW_MODEL", "gemini-3.5-flash"))
    # Who writes prompts: "ollama" (local Qwen, needs your PC) or "gemini" (works on any cloud server)
    prompt_provider = os.getenv("PROMPT_PROVIDER", "ollama").strip().lower()
    ollama_url = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434/api/chat")
    ollama_model = os.getenv("OLLAMA_MODEL", "qwen3:4b")

    # Accounts
    allow_signup = _bool("STUDIO_ALLOW_SIGNUP", True)
    session_days = _int("STUDIO_SESSION_DAYS", 7)

    # Uploads
    max_references = _int("STUDIO_MAX_REFERENCES", 10)
    max_per_field = _int("STUDIO_MAX_PER_FIELD", 3)
    max_upload_mb = _int("STUDIO_MAX_UPLOAD_MB", 10)

    # Web
    # Comma-separated origins allowed to call the API from a browser,
    # e.g. https://yourname.github.io  (no trailing slash, no path)
    cors_origins = [o.strip().rstrip("/") for o in os.getenv("STUDIO_CORS_ORIGINS", "").split(",") if o.strip()]
    serve_frontend = _bool("STUDIO_SERVE_FRONTEND", True)
    image_url_hours = _int("STUDIO_IMAGE_URL_HOURS", 6)
    agent_workers = _int("STUDIO_AGENT_WORKERS", 2)

    @property
    def prompt_model(self):
        return self.gemini_text_model if self.prompt_provider == "gemini" else self.ollama_model

    @property
    def db_path(self):
        return self.data_dir / "studio.sqlite3"

    @property
    def reference_dir(self):
        return self.data_dir / "references"

    @property
    def output_dir(self):
        return self.data_dir / "images"

    @property
    def secret_key(self):
        """Signs image links. Read from env, or created once and kept in the data folder."""
        key = os.getenv("STUDIO_SECRET_KEY", "").strip()
        if key:
            return key.encode()
        if getattr(self, "_secret", None):
            return self._secret
        path = self.data_dir / ".secret_key"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        try:  # O_EXCL so two server workers can't each write a different key
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(secrets.token_hex(32))
        except FileExistsError:
            pass
        self._secret = path.read_text().strip().encode()
        return self._secret


settings = Settings()
