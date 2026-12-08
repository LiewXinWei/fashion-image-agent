"""Test setup: temporary data folder, fake Qwen and Gemini, agents run synchronously."""
import io
import os
import sys
import tempfile
from pathlib import Path

os.environ["STUDIO_DATA_DIR"] = tempfile.mkdtemp()
os.environ["STUDIO_CORS_ORIGINS"] = "https://example.github.io"
os.environ.setdefault("GEMINI_API_KEY", "test")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.agents import pipeline
from app.clients import gemini, ollama
from app.main import app

pipeline.SYNC = True


class Fakes:
    def __init__(self):
        self.reset()

    def reset(self):
        self.qwen_calls, self.gen_calls, self.review_calls = [], [], []
        self.edit_calls, self.text_calls = [], []
        self.edit_error = None
        self.qwen_error = None
        self.gen_error = None
        self.review_error = None
        self.reviews = []  # queue of review dicts; default passes

    def qwen(self, system, payload, schema, **kw):
        self.qwen_calls.append(payload)
        if self.qwen_error:
            raise self.qwen_error
        return {"refined_prompt": f"Editorial photo: {payload['original_prompt']}, soft light, muted palette, 35mm."}

    def generate(self, prompt, ratio, images):
        self.gen_calls.append({"prompt": prompt, "ratio": ratio, "labels": [l for l, _, _ in images]})
        if self.gen_error:
            raise self.gen_error
        out = io.BytesIO()
        Image.new("RGB", (64, 80), "olive").save(out, "PNG")
        return out.getvalue()

    def edit(self, instruction, source_png, ratio, images):
        self.edit_calls.append({"instruction": instruction, "ratio": ratio, "labels": [l for l, _, _ in images],
                                "source_is_png": source_png[:4] == b"\x89PNG"})
        if self.edit_error:
            raise self.edit_error
        out = io.BytesIO()
        Image.new("RGB", (64, 80), "navy").save(out, "PNG")
        return out.getvalue()

    def text(self, system, user_text, schema):
        self.text_calls.append(user_text)
        return {"refined_prompt": "Gemini-written prompt for a model in a cafe, warm light, 50mm lens."}

    def review(self, instructions, png, refs, schema):
        self.review_calls.append({"instructions": instructions, "refs": [l for l, _, _ in refs]})
        if self.review_error:
            raise self.review_error
        if self.reviews:
            return self.reviews.pop(0)
        return {"score": 8, "passed": True, "issues": [], "suggested_prompt": ""}


FAKES = Fakes()
ollama.chat_json = FAKES.qwen
gemini.generate_image = FAKES.generate
gemini.review_json = FAKES.review
gemini.edit_image = FAKES.edit
gemini.text_json = FAKES.text


@pytest.fixture(autouse=True)
def _reset():
    from app.api import deps
    deps._attempts.clear()
    FAKES.reset()
    yield


@pytest.fixture
def fakes():
    return FAKES


def png_bytes(color="red", mode="RGB", size=(300, 200)):
    b = io.BytesIO()
    Image.new(mode, size, color).save(b, "PNG")
    return b.getvalue()


_n = [0]


def make_user(role="user"):
    """Returns (client, auth headers, user)."""
    _n[0] += 1
    email, pw = f"user{_n[0]}@example.com", "a-long-password-1"
    client = TestClient(app)
    if role == "admin":
        from app.services import auth
        auth.register(email, pw, "admin")
        r = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    else:
        r = client.post("/api/v1/auth/register", json={"email": email, "password": pw})
    assert r.status_code == 200, r.text
    data = r.json()
    return client, {"Authorization": f"Bearer {data['access_token']}"}, data["user"]
