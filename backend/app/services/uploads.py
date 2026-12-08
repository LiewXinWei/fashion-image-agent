"""Validation and clean-up of uploaded reference images."""
import re
from io import BytesIO

from PIL import Image, ImageOps

from ..config import settings

MAX_SIDE = 2048
Image.MAX_IMAGE_PIXELS = 50_000_000  # refuse decompression bombs

# Creative-direction fields that can hold images instead of text ("" = general reference).
FIELD_LABELS = {
    "": "general reference",
    "location": "location / setting",
    "model_notes": "model",
    "mood": "mood / aesthetic",
    "pose": "pose / action",
    "lighting": "lighting",
    "clothing_requirements": "clothing",
    "avoid": "things to avoid",
}


def clean_text(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def process_reference(data, original_name=""):
    """Check the upload is a real image and re-encode it (drops metadata, caps size)."""
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise ValueError(f"{original_name or 'Image'} is larger than {settings.max_upload_mb} MB.")
    try:
        with Image.open(BytesIO(data)) as probe:
            fmt = probe.format
            probe.verify()
        if fmt not in ("PNG", "JPEG", "WEBP"):
            raise ValueError
        image = Image.open(BytesIO(data))
        image = ImageOps.exif_transpose(image)
        image.load()
    except (ValueError, OSError, Image.DecompressionBombError) as error:
        raise ValueError(f"{original_name or 'File'} is not a valid PNG, JPEG or WebP image.") from error

    image.thumbnail((MAX_SIDE, MAX_SIDE))
    out = BytesIO()
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        image = image.convert("RGBA")
        image.save(out, "PNG", optimize=True)
        mime, ext = "image/png", "png"
    else:
        image = image.convert("RGB")
        image.save(out, "JPEG", quality=92)
        mime, ext = "image/jpeg", "jpg"
    return {"bytes": out.getvalue(), "mime": mime, "ext": ext, "width": image.width, "height": image.height,
            "original_name": clean_text(original_name)[:200]}
