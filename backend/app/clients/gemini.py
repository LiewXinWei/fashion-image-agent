"""Talks to the Gemini API: image generation and image review."""
import json
from io import BytesIO
from pathlib import Path

from PIL import Image

from ..config import settings, BACKEND_DIR


def _api_key():
    key = settings.gemini_api_key
    if not key:
        # Fall back to the v1 Streamlit secrets file so older setups keep working.
        legacy = BACKEND_DIR / ".streamlit" / "secrets.toml"
        if legacy.is_file():
            import tomllib
            key = str(tomllib.loads(legacy.read_text()).get("GEMINI_API_KEY", "")).strip()
    if not key or key.startswith("YOUR_"):
        raise RuntimeError("Set GEMINI_API_KEY in backend/.env.")
    return key


def _client():
    from google import genai
    return genai.Client(api_key=_api_key())


def _image_parts(contents, images):
    from google.genai import types
    for label, data, mime in images:
        contents.append(label)
        contents.append(types.Part.from_bytes(data=data, mime_type=mime))


def generate_image(prompt, aspect_ratio, labelled_images):
    """labelled_images: list of (label, bytes, mime). Returns PNG bytes."""
    contents = [prompt]
    if labelled_images:
        contents.append("Use the reference images below. Each one is labelled with what it is for.")
    _image_parts(contents, labelled_images)
    return _image_call(contents, aspect_ratio)


def edit_image(instruction, source_png, aspect_ratio, labelled_images):
    """Edit an existing image. labelled_images are extra pictures for the edit (e.g. a new background)."""
    contents = [instruction]
    _image_parts(contents, [("Image to edit:", source_png, "image/png")] + list(labelled_images))
    return _image_call(contents, aspect_ratio)


def _image_call(contents, aspect_ratio):
    from google.genai import types

    client = _client()
    try:
        response = client.models.generate_content(
            model=settings.gemini_image_model,
            contents=contents,
            config=types.GenerateContentConfig(
                response_modalities=["IMAGE"],
                image_config=types.ImageConfig(aspect_ratio=aspect_ratio),
            ),
        )
        for candidate in response.candidates or []:
            for part in (candidate.content.parts if candidate.content else None) or []:
                if part.inline_data and part.inline_data.data:
                    image = Image.open(BytesIO(part.inline_data.data))
                    image.load()
                    out = BytesIO()
                    image.save(out, "PNG")
                    return out.getvalue()
        raise RuntimeError("Gemini returned no image. Check model access, quota or safety filtering.")
    finally:
        client.close()


def text_json(system, user_text, schema):
    """Plain text-in, JSON-out call (used by the prompt agent when PROMPT_PROVIDER=gemini)."""
    from google.genai import types

    client = _client()
    try:
        response = client.models.generate_content(
            model=settings.gemini_text_model,
            contents=[user_text],
            config=types.GenerateContentConfig(
                system_instruction=system,
                response_mime_type="application/json",
                response_schema=schema,
                temperature=0.2,
            ),
        )
        return json.loads(response.text or "{}")
    finally:
        client.close()


def review_json(instructions, image_png, labelled_refs, schema):
    """Ask a Gemini text model to look at the generated image (and references) and reply in JSON."""
    from google.genai import types

    contents = [instructions, "Generated image:", types.Part.from_bytes(data=image_png, mime_type="image/png")]
    _image_parts(contents, labelled_refs)
    client = _client()
    try:
        response = client.models.generate_content(
            model=settings.gemini_review_model,
            contents=contents,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=schema,
                temperature=0.2,
            ),
        )
        return json.loads(response.text or "{}")
    finally:
        client.close()
