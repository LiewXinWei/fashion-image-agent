from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from ...repositories import briefs, users
from ...security import check_image_signature
from ..deps import oauth2

router = APIRouter(prefix="/images", tags=["Images"])


@router.get("/{kind}/{image_id}", summary="Get a reference (ref) or generated (gen) image",
            description="Use the signed `url` from a brief/run response, or call with a Bearer token.",
            responses={200: {"content": {"image/png": {}, "image/jpeg": {}}}})
def image(kind: Literal["ref", "gen"], image_id: str, exp: Optional[str] = None, sig: Optional[str] = None,
          download: bool = False, token: str = Depends(oauth2)):
    path, mime, owner = briefs.image_file(kind, image_id)
    if not path:
        raise HTTPException(404, "Image not found.")
    allowed = check_image_signature(kind, image_id, exp, sig)
    if not allowed:
        user = users.user_for_token(token)
        allowed = bool(user and (user["id"] == owner or user["role"] == "admin"))
    if not allowed:
        raise HTTPException(404, "Image not found.")
    headers = {"Cache-Control": "private, max-age=3600"}
    if download:
        return FileResponse(path, media_type=mime, filename=f"hvv_{image_id[:8]}{path.suffix}", headers=headers)
    return FileResponse(path, media_type=mime, headers=headers)
