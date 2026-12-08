import json
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from ...config import settings
from ...schemas import Run
from ...services import studio
from ..deps import current_user

router = APIRouter(prefix="/generations", tags=["Edits"])


@router.post("/{generation_id}/edits", response_model=Run, status_code=201,
             summary="Edit a generated image (background, expression, outfit...)",
             description="""Starts an edit run: **Edit agent** (Gemini changes the image) then **Review agent**
(checks the change was made and the rest stayed the same).

Multipart form. `images` are optional extra pictures for the edit (e.g. the new background),
`notes` a matching JSON list (e.g. `["use as the new background"]`), `options` JSON like
`{"review": true, "retries": 1}`. The edited image is saved as a new generation linked to the original,
so you can edit it again. Poll `GET /api/v1/runs/{id}` for progress.""")
async def edit_generation(
    generation_id: str,
    instruction: str = Form(..., description='What to change, e.g. "change the background to a beach at sunset"'),
    options: str = Form("{}", description='JSON, e.g. {"review": true, "retries": 0}'),
    notes: str = Form("[]", description="JSON list, one optional note per image"),
    images: Optional[List[UploadFile]] = File(None),
    user=Depends(current_user),
):
    try:
        opts, note_list = json.loads(options), json.loads(notes)
        assert isinstance(opts, dict) and isinstance(note_list, list)
    except (ValueError, AssertionError):
        raise HTTPException(400, "Malformed form data.")
    files = []
    for upload in [f for f in (images or []) if f.filename]:
        files.append((await upload.read(settings.max_upload_mb * 1024 * 1024 + 1), upload.filename))
    try:
        return await run_in_threadpool(studio.start_edit, user, generation_id, instruction, files, note_list, opts)
    except studio.NotFound as error:
        raise HTTPException(404, str(error))
    except ValueError as error:
        raise HTTPException(400, str(error))
