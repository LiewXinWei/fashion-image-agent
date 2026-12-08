import json
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from ...config import settings
from ...schemas import Brief, BriefCreated, BriefPage, Run, RunOptions
from ...services import studio
from ..deps import current_user

router = APIRouter(prefix="/briefs", tags=["Briefs"])


@router.post("", response_model=BriefCreated, status_code=201,
             summary="Create a brief and start the agents",
             description="""Multipart form. `details` and `options` are JSON strings.

Images: send each file as `images`. `fields` is a JSON list, one entry per image, saying which
creative-direction field it replaces: `location`, `model_notes`, `mood`, `pose`, `lighting`,
`clothing_requirements`, `avoid` (or `""` for a general reference). `notes` is an optional matching list.

The run starts in the background. Poll `GET /api/v1/runs/{id}` for progress.""")
async def create_brief(
    prompt: str = Form(..., description="What the image should show"),
    details: str = Form("{}", description='JSON, e.g. {"mood":"calm","aspect_ratio":"4:5"}'),
    options: str = Form("{}", description='JSON RunOptions, e.g. {"review":true,"retries":1}'),
    fields: str = Form("[]", description='JSON list, one per image, e.g. ["location","pose"]'),
    notes: str = Form("[]", description="JSON list of optional notes, one per image"),
    images: Optional[List[UploadFile]] = File(None),
    user=Depends(current_user),
):
    try:
        raw_details, raw_options = json.loads(details), json.loads(options)
        field_list, note_list = json.loads(fields), json.loads(notes)
        assert isinstance(raw_details, dict) and isinstance(raw_options, dict)
        assert isinstance(field_list, list) and isinstance(note_list, list)
        opts = RunOptions(**raw_options).model_dump()
    except (ValueError, AssertionError, TypeError) as error:
        raise HTTPException(400, f"Malformed form data: {error}")

    uploads = [f for f in (images or []) if f.filename]
    files = []
    for upload in uploads:
        files.append((await upload.read(settings.max_upload_mb * 1024 * 1024 + 1), upload.filename))

    def work():
        prepared = studio.prepare_uploads(files, field_list, note_list)
        return studio.create_brief(user, prompt, studio.clean_details(raw_details), prepared,
                                   studio.clean_options(opts))
    try:
        brief, run = await run_in_threadpool(work)
    except ValueError as error:
        raise HTTPException(400, str(error))
    return {"brief": brief, "run": run}


@router.get("", response_model=BriefPage, summary="My briefs (newest first)")
def my_briefs(q: str = "", limit: int = 30, offset: int = 0, user=Depends(current_user)):
    items, total = studio.list_briefs(user["id"], q, limit, offset)
    return {"items": items, "total": total}


@router.get("/{brief_id}", response_model=Brief, summary="One brief with images, generations and runs")
def one_brief(brief_id: str, user=Depends(current_user)):
    try:
        return studio.get_brief(user, brief_id)
    except studio.NotFound as error:
        raise HTTPException(404, str(error))


@router.post("/{brief_id}/runs", response_model=Run, status_code=201,
             summary="Run the agents again on an existing brief",
             description="Pass `prompt` to skip Qwen and use your own prompt.")
def new_run(brief_id: str, body: RunOptions, user=Depends(current_user)):
    try:
        return studio.start_run(user, brief_id, studio.clean_options(body.model_dump()))
    except studio.NotFound as error:
        raise HTTPException(404, str(error))
    except ValueError as error:
        raise HTTPException(400, str(error))
