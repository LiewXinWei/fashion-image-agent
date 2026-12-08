"""Read-only admin views."""
from ..repositories import briefs, users
from .studio import list_briefs


def overview():
    return {"stats": briefs.stats(), "users": users.all_with_counts()}


def all_briefs(user_id, query, limit, offset):
    return list_briefs(user_id or None, query, limit, offset)
