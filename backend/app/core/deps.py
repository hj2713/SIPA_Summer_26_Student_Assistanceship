"""FastAPI dependencies for authentication and per-request workspace authorization.

Extracts and decodes JWTs, verifies user existence in the database,
and enforces per-request workspace membership without global RAM state.
"""
import logging
import os
import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, Query, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import settings
from app.core.request_context import set_current_user_id
from app.schemas.thread import CurrentUser

logger = logging.getLogger(__name__)

_bearer = HTTPBearer(auto_error=True)


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(_bearer)],
    request: Request = None,
) -> CurrentUser:
    """Verify the JWT and return the authenticated user.

    Raises:
        HTTPException 401: on any verification or user lookup failure.
    """
    token = credentials.credentials
    is_test_env = os.environ.get("TEST_MODE", "").lower() in ("1", "true", "yes")

    import jwt
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET,
            algorithms=["HS256"],
            options={"verify_aud": False},
        )
        user_id: str = payload.get("sub", "")
        if not user_id:
            raise ValueError("Missing 'sub' claim")

        is_admin = False
        can_add = False
        can_delete = False
        email = payload.get("email")

        from app.repositories import get_db_session
        with get_db_session() as session:
            row = session.users.get_by_id(user_id)
            if not row:
                if is_test_env:
                    is_admin = True
                    can_add = True
                    can_delete = True
                    email = email or f"{user_id}@test.local"
                    session.users.create(
                        user_id=user_id,
                        email=email,
                        password_hash="TEST_AUTH_NO_PASSWORD",
                        is_admin=1,
                        can_add=1,
                        can_delete=1,
                    )
                else:
                    raise ValueError(f"User {user_id} does not exist")
            else:
                is_admin = bool(row["is_admin"])
                can_add = bool(row["can_add"])
                can_delete = bool(row["can_delete"])
                email = row.get("email") or payload.get("email")

        set_current_user_id(user_id)
        if request is not None and row:
            request.state._auth_user_row = dict(row)
        return CurrentUser(
            id=user_id,
            email=email or payload.get("email"),
            jwt=token,
            is_admin=is_admin,
            can_add=can_add,
            can_delete=can_delete,
        )
    except Exception as e:
        error_module = type(e).__module__
        if error_module.startswith(("psycopg", "psycopg_pool")):
            logger.error("Database unavailable during authentication: %s", e)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Database temporarily unavailable",
            )
        logger.warning("JWT verification failed: %s", e)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )


CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]


def _check_membership(session, workspace_id: str, user_email: str) -> str | None:
    """Return active membership role or None if the user is not an active member."""
    if not user_email:
        return None
    from app.routes.auth import _get_workspace_role
    return _get_workspace_role(session, workspace_id, user_email)


def resolve_user_workspace_id(
    current_user: CurrentUser,
    workspace_id: str | None = None,
    request: Request | None = None,
) -> str:
    """Resolve and authorize a workspace_id strictly for the current request & user.

    Never uses process-global mutable RAM state and never auto-creates arbitrary workspaces.
    """
    from app.core.workspace import set_active_workspace
    from app.repositories import get_db_session

    candidate = (workspace_id or "").strip() or None
    if not candidate and request is not None:
        header_ws = request.headers.get("X-Workspace-ID")
        if header_ws and header_ws.strip():
            candidate = header_ws.strip()

    is_test_env = os.environ.get("TEST_MODE", "").lower() in ("1", "true", "yes")
    user_email = (current_user.email or "").strip().lower()

    if is_test_env:
        if not candidate or candidate.upper() in ("PRODUCTION", "QA"):
            candidate = "TEST"
        if candidate == "TEST" and (
            user_email == "test@test.com" or user_email.endswith("@test.local")
        ):
            set_active_workspace("TEST")
            return "TEST"
        with get_db_session() as session:
            role = _check_membership(session, candidate, user_email)
            if not role:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"You are not a member of workspace '{candidate}'.",
                )
        set_active_workspace(candidate)
        return candidate

    with get_db_session() as session:
        if candidate:
            if candidate.upper() in ("QA", "TEST") and user_email != "test@test.com":
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"You are not a member of workspace '{candidate}'.",
                )
            if candidate.upper() == "PRODUCTION":
                candidate = "ws_prod_00000001"
            role = _check_membership(session, candidate, user_email)
            if not role:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"You are not a member of workspace '{candidate}'.",
                )
            set_active_workspace(candidate)
            return candidate

        # No workspace_id supplied: fall back to the caller's own active workspace
        member_rows = session.workspaces.list_for_user(user_email)
        valid_rows = [
            r for r in member_rows
            if r["id"] not in ("QA", "TEST") or user_email == "test@test.com"
        ]
        if valid_rows:
            resolved = valid_rows[0]["id"]
            set_active_workspace(resolved)
            return resolved

        # Provision a personal workspace if the verified user has none yet
        user_prefix = (user_email.split("@")[0] if "@" in user_email else "USER").upper()
        personal_ws_id = f"ws_{uuid.uuid4().hex[:12]}"
        personal_ws_name = f"{user_prefix}'S WORKSPACE"
        session.workspaces.create(workspace_id=personal_ws_id, name=personal_ws_name)
        if hasattr(session, "conn") and session.conn:
            cursor = session.conn.cursor()
            m_id = str(uuid.uuid4())
            if settings.DB_PROVIDER.lower() == "postgres":
                cursor.execute(
                    "UPDATE workspaces SET created_by = %s WHERE id = %s;",
                    (user_email, personal_ws_id),
                )
                cursor.execute(
                    "INSERT INTO workspace_memberships (id, workspace_id, user_email, role) VALUES (%s, %s, %s, 'owner') ON CONFLICT DO NOTHING;",
                    (m_id, personal_ws_id, user_email),
                )
            else:
                cursor.execute(
                    "UPDATE workspaces SET created_by = ? WHERE id = ?;",
                    (user_email, personal_ws_id),
                )
                cursor.execute(
                    "INSERT OR IGNORE INTO workspace_memberships (id, workspace_id, user_email, role) VALUES (?, ?, ?, 'owner');",
                    (m_id, personal_ws_id, user_email),
                )
        set_active_workspace(personal_ws_id)
        return personal_ws_id


def get_workspace_id(
    current_user: CurrentUserDep,
    request: Request,
    workspace_id: str | None = Query(default=None),
) -> str:
    """FastAPI dependency that resolves and authorizes the active workspace for this request."""
    return resolve_user_workspace_id(current_user, workspace_id=workspace_id, request=request)
