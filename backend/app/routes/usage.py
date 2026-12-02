from fastapi import APIRouter, HTTPException, Query, Request, status
from typing import Optional, Literal
from app.core.deps import CurrentUserDep, resolve_user_workspace_id
from app.repositories import get_db_session

router = APIRouter(prefix="/api/usage", tags=["usage"])


@router.get("/stats")
def get_usage_stats(
    current_user: CurrentUserDep,
    request: Request,
    timeframe: Literal["last_hour", "last_day", "last_7_days", "all"] = Query("last_day"),
    campaign_id: Optional[str] = Query(None),
    thread_id: Optional[str] = Query(None),
    workspace_id: Optional[str] = Query(None),
    scope: Optional[Literal["personal", "workspace", "personal_in_workspace"]] = Query("personal"),
):
    """Retrieve isolated summarized, categorized, and timestamped cost & token statistics."""
    resolved_ws = resolve_user_workspace_id(current_user, workspace_id=workspace_id, request=request)
    with get_db_session() as session:
        if campaign_id:
            camp = session.dashboards.get_by_id(campaign_id)
            if camp and camp.get("workspace_id") and camp.get("workspace_id") != resolved_ws:
                resolve_user_workspace_id(current_user, workspace_id=camp.get("workspace_id"))
        if thread_id:
            th = session.threads.get_by_id(thread_id)
            if th and str(th.get("user_id")) != str(current_user.id):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You do not have access to this thread's usage stats.",
                )
        return session.usage_logs.get_usage_stats(
            timeframe=timeframe,
            campaign_id=campaign_id,
            thread_id=thread_id,
            user_id=current_user.id,
            workspace_id=resolved_ws,
            scope=scope,
        )
