from fastapi import APIRouter

from ... import __version__
from ...agents import pipeline
from ...config import settings
from ...schemas import Config
from ...services.uploads import FIELD_LABELS

router = APIRouter(tags=["Meta"])


@router.get("/config", response_model=Config, summary="Public settings the frontend needs")
def config():
    return {
        "version": __version__,
        "allow_signup": settings.allow_signup,
        "max_references": settings.max_references,
        "max_per_field": settings.max_per_field,
        "max_upload_mb": settings.max_upload_mb,
        "image_model": settings.gemini_image_model,
        "review_model": settings.gemini_review_model,
        "refine_model": settings.prompt_model,
        "prompt_provider": settings.prompt_provider,
        "image_fields": {k: v for k, v in FIELD_LABELS.items() if k},
        "agents": pipeline.describe("generate"),
        "edit_agents": pipeline.describe("edit"),
    }


@router.get("/health", summary="Is the API up")
def health():
    return {"ok": True}
