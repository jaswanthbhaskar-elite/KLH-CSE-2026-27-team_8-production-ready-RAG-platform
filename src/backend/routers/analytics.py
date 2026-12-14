"""
Administrator analytics: aggregates only. No question, answer, user id or e-mail is returned.

GET /admin/analytics/knowledge | queries | feedback | usage
"""

from fastapi import APIRouter, Depends

from activity import analytics
from auth.deps import AuthUser, require_admin

router = APIRouter(prefix="/admin/analytics", tags=["Analytics (administrators)"])


def _wrap(data: dict, admin: AuthUser) -> dict:
    return {**data, "trace_id": str(admin.trace_id)}


@router.get("/knowledge", summary="Documents and chunks")
def knowledge(admin: AuthUser = Depends(require_admin)):
    return _wrap(analytics.knowledge(), admin)


@router.get("/queries", summary="Query activity")
def queries(admin: AuthUser = Depends(require_admin)):
    return _wrap(analytics.queries(), admin)


@router.get("/feedback", summary="User feedback")
def feedback(admin: AuthUser = Depends(require_admin)):
    return _wrap(analytics.feedback(), admin)


@router.get("/usage", summary="Usage insights")
def usage(admin: AuthUser = Depends(require_admin)):
    return _wrap(analytics.usage(), admin)
