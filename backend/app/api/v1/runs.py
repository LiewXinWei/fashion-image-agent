from fastapi import APIRouter, Depends, HTTPException

from ...schemas import ContinueRequest, Run
from ...services import studio
from ..deps import current_user

router = APIRouter(prefix="/runs", tags=["Agent runs"])


@router.get("/{run_id}", response_model=Run, summary="Run status and every agent step so far",
            description="Poll this every second or two while `status` is `queued` or `running`.")
def get_run(run_id: str, user=Depends(current_user)):
    try:
        return studio.get_run(user, run_id)
    except studio.NotFound as error:
        raise HTTPException(404, str(error))


@router.post("/{run_id}/continue", response_model=Run,
             summary="Continue a paused run (after the prompt agent)",
             description="Optionally send an edited prompt. The image agent and review agent then run.")
def continue_run(run_id: str, body: ContinueRequest, user=Depends(current_user)):
    try:
        return studio.continue_run(user, run_id, body.prompt, body.aspect_ratio, body.use_references)
    except studio.NotFound as error:
        raise HTTPException(404, str(error))
    except studio.Conflict as error:
        raise HTTPException(409, str(error))
    except ValueError as error:
        raise HTTPException(400, str(error))
