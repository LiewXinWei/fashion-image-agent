from fastapi import APIRouter, Depends

from ...schemas import AdminOverview, BriefPage
from ...services import admin
from ..deps import admin_user

router = APIRouter(prefix="/admin", tags=["Admin"], dependencies=[Depends(admin_user)])


@router.get("/overview", response_model=AdminOverview, summary="Totals and every account")
def overview():
    return admin.overview()


@router.get("/briefs", response_model=BriefPage, summary="Every user's briefs, filter by user or text")
def all_briefs(user_id: str = "", q: str = "", limit: int = 30, offset: int = 0):
    items, total = admin.all_briefs(user_id, q, limit, offset)
    return {"items": items, "total": total}
