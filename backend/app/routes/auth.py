import os
import time
import uuid
import jwt
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, HTTPException, status, Depends, Request
from pydantic import BaseModel


from app.core.config import settings
from app.core.database import hash_password, verify_password
from app.repositories import get_db_session
from app.core.deps import CurrentUserDep, resolve_user_workspace_id
from app.core.rate_limit import rate_limit
from app.core.llm_credentials import (
    LLMCredentialsResponse,
    LLMCredentialsUpdate,
    get_user_llm_credentials,
    get_user_llm_credentials_for_provider,
    get_user_llm_credentials_summary,
    update_user_llm_credentials,
)

import logging
router = APIRouter(prefix="/api/auth", tags=["auth"])
logger = logging.getLogger(__name__)


def _get_workspace_role(session, workspace_id: str, user_email: str) -> str | None:
    """Return the user's role in a workspace ('owner', 'admin', 'member') or None if not a member or still pending.
    
    This is the single source of truth for workspace authorization.
    All workspace-scoped permission checks should use this helper.
    """
    try:
        if hasattr(session, "conn") and session.conn:
            cursor = session.conn.cursor()
            if is_postgres_session(session):
                cursor.execute(
                    "SELECT role, status FROM workspace_memberships WHERE LOWER(workspace_id) = LOWER(%s) AND LOWER(user_email) = %s;",
                    (workspace_id, user_email.lower())
                )
            else:
                cursor.execute(
                    "SELECT role, status FROM workspace_memberships WHERE LOWER(workspace_id) = LOWER(?) AND LOWER(user_email) = ?;",
                    (workspace_id, user_email.lower())
                )
            row = cursor.fetchone()
            if row:
                if isinstance(row, (list, tuple)):
                    role_val = row[0]
                    status_val = row[1] if len(row) > 1 else "active"
                elif hasattr(row, "keys"):
                    role_val = row["role"]
                    status_val = row["status"] if "status" in row.keys() else "active"
                else:
                    role_val = str(row[0])
                    status_val = "active"
                
                # Pending invitations do not grant workspace access until explicitly accepted
                if status_val == "pending" and role_val != "owner":
                    return None
                return role_val
    except Exception as e:
        logger.warning(f"Error checking workspace role: {e}")
    return None


def _require_workspace_member(session, workspace_id: str, user_email: str) -> str:
    """Require user to be a workspace member. Returns role or raises 403."""
    role = _get_workspace_role(session, workspace_id, user_email)
    if not role:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"You are not a member of workspace '{workspace_id}'."
        )
    return role


def _require_workspace_admin(session, workspace_id: str, user_email: str) -> str:
    """Require user to be a workspace owner or admin. Returns role or raises 403."""
    role = _require_workspace_member(session, workspace_id, user_email)
    if role not in ("owner", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only workspace owners and admins can perform this action."
        )
    return role

def is_postgres_session(session) -> bool:
    if settings.DB_PROVIDER.lower() == "postgres":
        return True
    conn_obj = getattr(session, "conn", None)
    if conn_obj:
        conn_str = str(type(conn_obj)).lower()
        return "psycopg" in conn_str or "pg" in conn_str or hasattr(conn_obj, "pg_conn")
    return False

class AuthRequest(BaseModel):
    email: str
    password: str

class UserResponse(BaseModel):
    id: str
    email: str
    is_admin: bool = False
    can_add: bool = False
    can_delete: bool = False

class SessionResponse(BaseModel):
    access_token: str
    user: UserResponse

class AuthResponse(BaseModel):
    session: SessionResponse
    user: UserResponse

class PermissionsUpdate(BaseModel):
    can_add: bool
    can_delete: bool

class WorkspaceResponse(BaseModel):
    id: str
    name: str

class WorkspaceCreate(BaseModel):
    name: str

class AccountProfileResponse(BaseModel):
    id: str
    email: str
    name: str
    is_admin: bool = False
    can_add: bool = False
    can_delete: bool = False
    has_password: bool = True
    auth_method: str = "password"
    created_at: Optional[str] = None

class AccountUpdateRequest(BaseModel):
    email: Optional[str] = None
    current_password: Optional[str] = None
    new_password: Optional[str] = None

class AccountUpdateResponse(BaseModel):
    user: AccountProfileResponse
    access_token: Optional[str] = None
    message: str

def create_jwt(user_id: str, email: str) -> str:
    """Generate a JWT token for local authentication."""
    now = int(time.time())
    payload = {
        "sub": user_id,
        "email": email,
        "iat": now,
        "exp": now + (30 * 24 * 3600)  # 30 days
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm="HS256")

@router.post("/signup", response_model=AuthResponse, dependencies=[Depends(rate_limit("auth_signup", max_requests=10, window_seconds=60))])
def signup(payload: AuthRequest, current_user: CurrentUserDep):
    """Create a new user. Restricted to admin users only."""
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admin users can create new users"
        )

    email = payload.email.strip().lower()
    password = payload.password
    
    if len(password) < 6:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be at least 6 characters long"
        )

    with get_db_session() as session:
        # Check if user already exists
        if session.users.get_by_email(email):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User already registered"
            )
        
        # Create user
        user_id = str(uuid.uuid4())
        pwd_hash = hash_password(password)
        row = session.users.create(
            user_id=user_id,
            email=email,
            password_hash=pwd_hash,
            is_admin=0,
            can_add=0,
            can_delete=0
        )

    token = create_jwt(user_id, email)
    user_data = UserResponse(
        id=user_id,
        email=email,
        is_admin=bool(row["is_admin"]),
        can_add=bool(row["can_add"]),
        can_delete=bool(row["can_delete"])
    )
    session_data = SessionResponse(access_token=token, user=user_data)
    return AuthResponse(session=session_data, user=user_data)

@router.post("/login", response_model=AuthResponse, dependencies=[Depends(rate_limit("auth_login", max_requests=15, window_seconds=60))])
def login(payload: AuthRequest):
    email = payload.email.strip().lower()
    password = payload.password

    with get_db_session() as session:
        row = session.users.get_by_email(email)
        
        if not row or not verify_password(password, row["password_hash"]):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password"
            )
        
        user_id = row["id"]
        is_admin = bool(row["is_admin"])
        can_add = bool(row["can_add"])
        can_delete = bool(row["can_delete"])

    token = create_jwt(user_id, email)
    user_data = UserResponse(
        id=user_id,
        email=email,
        is_admin=is_admin,
        can_add=can_add,
        can_delete=can_delete
    )
    session_data = SessionResponse(access_token=token, user=user_data)
    return AuthResponse(session=session_data, user=user_data)


def _has_real_password(pwd_hash: str | None) -> bool:
    """Return True if pwd_hash represents an actual user-configured password."""
    if not pwd_hash:
        return False
    val = str(pwd_hash)
    if val.startswith(("oauth_", "EXTERNAL_AUTH", "TEST_AUTH", "mock_")):
        return False
    if val.startswith("hash_"):
        return True
    return ":" in val


def _verify_supabase_oauth_token(token: str | None) -> str:
    """Cryptographically verify a Supabase OAuth access_token and return the verified lowercase email."""
    if not token or not token.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Verified OAuth token is required.",
        )
    raw_token = token.strip()

    # 1. Fast local verification when SUPABASE_JWT_SECRET is configured (HS256)
    if settings.SUPABASE_JWT_SECRET:
        try:
            claims = jwt.decode(
                raw_token,
                settings.SUPABASE_JWT_SECRET,
                algorithms=["HS256"],
                options={"verify_aud": False},
            )
            email = (claims.get("email") or "").strip().lower()
            if email:
                return email
        except jwt.PyJWTError as exc:
            # Fall through to /auth/v1/user if Supabase uses ES256/RS256 or secret differs
            logger.debug("SUPABASE_JWT_SECRET decode fell back to Auth API: %s", exc)

    # 2. Verify directly with Supabase Auth REST API (/auth/v1/user)
    supabase_url = (settings.SUPABASE_URL or "").rstrip("/")
    api_key = settings.SUPABASE_SERVICE_ROLE_KEY or settings.SUPABASE_ANON_KEY
    if supabase_url and api_key:
        import httpx
        try:
            with httpx.Client(timeout=10.0) as client:
                res = client.get(
                    f"{supabase_url}/auth/v1/user",
                    headers={
                        "Authorization": f"Bearer {raw_token}",
                        "apikey": api_key,
                    },
                )
            if res.status_code == 200:
                user_json = res.json()
                email = (user_json.get("email") or "").strip().lower()
                if email:
                    return email
        except Exception as exc:
            logger.warning("Supabase OAuth user verification failed: %s", exc)

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired Google OAuth token.",
    )


@router.get("/me", response_model=AccountProfileResponse)
def get_current_user_profile(
    current_user: CurrentUserDep,
    request: Request,
):
    """Retrieve full account details for the authenticated user."""
    row = getattr(request.state, "_auth_user_row", None)
    if not row:
        with get_db_session() as session:
            row = session.users.get_by_id(current_user.id)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
        
    email = row["email"]
    name = email.split("@")[0].replace(".", " ").title()
    pwd_hash = str(row.get("password_hash") or "")

    has_password = _has_real_password(pwd_hash)
    auth_method = "password" if has_password else "google"
    created_at_val = str(row.get("created_at") or "")

    return AccountProfileResponse(
        id=row["id"],
        email=email,
        name=name,
        is_admin=bool(row.get("is_admin", 0)),
        can_add=bool(row.get("can_add", 0)),
        can_delete=bool(row.get("can_delete", 0)),
        has_password=has_password,
        auth_method=auth_method,
        created_at=created_at_val,
    )


@router.put("/account", response_model=AccountUpdateResponse)
def update_account(payload: AccountUpdateRequest, current_user: CurrentUserDep):
    """Update password for the current user (Google users can set an initial password too)."""
    with get_db_session() as session:
        row = session.users.get_by_id(current_user.id)
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

        updates: Dict[str, Any] = {}
        new_token = None

        if payload.email and payload.email.strip().lower() != row["email"].lower():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Account email is permanent and cannot be changed."
            )

        if payload.new_password:
            if len(payload.new_password) < 6:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="New password must be at least 6 characters")
            
            current_hash = str(row.get("password_hash") or "")
            if _has_real_password(current_hash):
                if not payload.current_password:
                    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is required to change password")
                is_valid = (
                    current_hash == f"hash_{payload.current_password}"
                    if current_hash.startswith("hash_")
                    else verify_password(payload.current_password, current_hash)
                )
                if not is_valid:
                    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect")
            
            updates["password_hash"] = hash_password(payload.new_password)

        if updates:
            updated_row = session.users.update(current_user.id, updates)
        else:
            updated_row = row

        updated_email = updated_row["email"]
        if "email" in updates:
            new_token = create_jwt(current_user.id, updated_email)

        name = updated_email.split("@")[0].replace(".", " ").title()
        pwd_hash = str(updated_row.get("password_hash") or "")
        has_password = _has_real_password(pwd_hash)
        auth_method = "password" if has_password else "google"

        profile = AccountProfileResponse(
            id=updated_row["id"],
            email=updated_email,
            name=name,
            is_admin=bool(updated_row.get("is_admin", 0)),
            can_add=bool(updated_row.get("can_add", 0)),
            can_delete=bool(updated_row.get("can_delete", 0)),
            has_password=has_password,
            auth_method=auth_method,
            created_at=str(updated_row.get("created_at") or ""),
        )

        return AccountUpdateResponse(
            user=profile,
            access_token=new_token,
            message="Account settings updated successfully.",
        )


@router.get("/pricing")
def get_model_pricing_matrix():
    """List all model pricing rates from the database."""
    from app.core.database import get_db_conn
    with get_db_conn() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT model_id, provider, input_cost_per_million, output_cost_per_million, cache_read_input_cost_per_million, updated_at, source FROM model_pricing ORDER BY provider, model_id;")
        rows = cursor.fetchall()
        results = []
        for r in rows:
            if isinstance(r, (tuple, list)):
                results.append({
                    "model_id": r[0],
                    "provider": r[1],
                    "input_cost_per_million": float(r[2]),
                    "output_cost_per_million": float(r[3]),
                    "cache_read_input_cost_per_million": float(r[4]) if r[4] is not None else round(float(r[2]) * 0.25, 4),
                    "updated_at": str(r[5]),
                    "source": r[6]
                })
            else:
                rd = dict(r) if hasattr(r, "keys") else {}
                input_cost = float(rd.get("input_cost_per_million", 0))
                cache_cost = rd.get("cache_read_input_cost_per_million")
                results.append({
                    "model_id": rd.get("model_id"),
                    "provider": rd.get("provider"),
                    "input_cost_per_million": input_cost,
                    "output_cost_per_million": float(rd.get("output_cost_per_million", 0)),
                    "cache_read_input_cost_per_million": float(cache_cost) if cache_cost is not None else round(input_cost * 0.25, 4),
                    "updated_at": str(rd.get("updated_at") or ""),
                    "source": rd.get("source", "default")
                })
        return results


@router.post("/pricing/sync")
async def sync_pricing_rates(current_user: CurrentUserDep):
    """Trigger on-demand sync of model pricing from LiteLLM community JSON (Admin only)."""
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admin users can sync global model pricing."
        )
    from app.services.pricing_sync_service import sync_litellm_model_pricing
    result = await sync_litellm_model_pricing(force=True)
    return result


@router.get("/users", response_model=list[UserResponse])
def list_users(current_user: CurrentUserDep):
    """Retrieve all registered users and their permissions. Restricted to admins."""
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admin users can access the user registry"
        )
    with get_db_session() as session:
        rows = session.users.list_all()
        return [
            UserResponse(
                id=row["id"],
                email=row["email"],
                is_admin=bool(row["is_admin"]),
                can_add=bool(row["can_add"]),
                can_delete=bool(row["can_delete"])
            )
            for row in rows
        ]

@router.get("/llm-credentials", response_model=LLMCredentialsResponse)
def read_llm_credentials(current_user: CurrentUserDep):
    """Return the current user's LLM settings without exposing the API key."""
    return get_user_llm_credentials_summary(current_user.id)

@router.put("/llm-credentials", response_model=LLMCredentialsResponse)
def save_llm_credentials(payload: LLMCredentialsUpdate, current_user: CurrentUserDep):
    """Save encrypted LLM settings for the current user."""
    try:
        return update_user_llm_credentials(current_user.id, payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


class VerifyLLMCredentialsPayload(BaseModel):
    provider: str
    api_key: str | None = None
    base_url: str | None = None
    save: bool = True


class VerifyLLMCredentialsResponse(BaseModel):
    success: bool
    models: list[str] = []
    error: str | None = None
    latency_ms: int | None = None
    test_output: str | None = None


@router.post("/llm-credentials/verify", response_model=VerifyLLMCredentialsResponse, dependencies=[Depends(rate_limit("llm_verify", max_requests=15, window_seconds=60))])
async def verify_llm_credentials(
    payload: VerifyLLMCredentialsPayload,
    current_user: CurrentUserDep
):
    """Verify LLM provider credentials by executing a live test call, measuring latency, and returning models."""
    import logging
    import time
    logger = logging.getLogger(__name__)

    start_time = time.perf_counter()
    provider = payload.provider.strip().lower()
    norm_prov = "gemini" if provider in ("google", "gemini") else ("openrouter" if provider in ("openrouter", "deepseek", "kimi") else provider)
    api_key = (payload.api_key or "").strip()
    base_url = (payload.base_url or "").strip() or None

    is_saved_key_test = False
    if not api_key:
        # Check if user has an existing saved key in the DB to test
        try:
            saved_cred = get_user_llm_credentials_for_provider(str(current_user.id), norm_prov)
            if saved_cred and saved_cred.api_key:
                api_key = saved_cred.api_key
                is_saved_key_test = True
                if not base_url and saved_cred.base_url:
                    base_url = saved_cred.base_url
            else:
                return VerifyLLMCredentialsResponse(
                    success=False,
                    models=[],
                    error=f"API key cannot be empty. No saved key found in vault for {norm_prov.upper()}.",
                )
        except ValueError as val_err:
            return VerifyLLMCredentialsResponse(
                success=False,
                models=[],
                error=str(val_err),
            )
        except Exception as cred_err:
            logger.warning(f"Failed to fetch saved credentials for provider {norm_prov}: {cred_err}")
            return VerifyLLMCredentialsResponse(
                success=False,
                models=[],
                error=f"API key cannot be empty. Could not retrieve saved key: {cred_err}",
            )

        if not api_key:
            return VerifyLLMCredentialsResponse(success=False, models=[], error="API key cannot be empty")

    models = []
    test_output = "YES"
    try:
        if provider in ("google", "gemini"):
            from google import genai
            from google.genai import types
            client = genai.Client(api_key=api_key)
            # Test call: prompt for YES confirmation
            res = await client.aio.models.generate_content(
                model="gemini-2.5-flash",
                contents="Respond with YES if you are working.",
                config=types.GenerateContentConfig(max_output_tokens=5)
            )
            if hasattr(res, "text") and res.text:
                test_output = res.text.strip()
            # List models
            try:
                m_list = client.models.list()
                models = [m.name.replace("models/", "") for m in m_list if "gemini" in m.name]
            except Exception:
                models = [
                    "gemini-2.5-flash",
                    "gemini-2.5-pro",
                    "gemini-1.5-flash",
                    "gemini-1.5-pro",
                    "gemini-3.1-flash-lite-preview"
                ]

        elif provider == "anthropic":
            import anthropic
            client = anthropic.AsyncAnthropic(api_key=api_key)
            # Test call: prompt for YES confirmation
            res = await client.messages.create(
                model="claude-3-5-haiku-20241022",
                max_tokens=5,
                messages=[{"role": "user", "content": "Respond with YES if you are working."}]
            )
            if res.content and hasattr(res.content[0], "text"):
                test_output = res.content[0].text.strip()
            models = [
                "claude-sonnet-5",
                "claude-opus-4.8",
                "claude-opus-4.7",
                "claude-sonnet-4-5",
                "claude-sonnet-4.6",
                "claude-haiku-4.5",
                "claude-3-5-sonnet-latest",
                "claude-3-5-sonnet-20241022",
                "claude-3-5-haiku-latest",
                "claude-3-5-haiku-20241022",
                "claude-3-opus-latest",
                "claude-3-opus-20240229",
                "claude-3-sonnet-20240229",
                "claude-3-haiku-20240307",
            ]

        elif provider == "openai":
            import openai
            client = openai.AsyncOpenAI(api_key=api_key, base_url=base_url)
            # Test call: prompt for YES confirmation
            res = await client.chat.completions.create(
                model="gpt-4o-mini",
                max_tokens=5,
                messages=[{"role": "user", "content": "Respond with YES if you are working."}]
            )
            if res.choices and res.choices[0].message and res.choices[0].message.content:
                test_output = res.choices[0].message.content.strip()
            # List models
            try:
                m_list = await client.models.list()
                models = [m.id for m in m_list.data if any(x in m.id for x in ["gpt-", "o1-", "o3-"])]
            except Exception:
                pass
            if not models:
                models = ["gpt-4o", "gpt-4o-mini", "o1-preview", "o1-mini", "gpt-4-turbo"]

        elif provider in ("openrouter", "deepseek", "kimi"):
            import httpx
            # Verify key using OpenRouter auth check
            async with httpx.AsyncClient() as http_client:
                auth_res = await http_client.get(
                    "https://openrouter.ai/api/v1/auth/key",
                    headers={"Authorization": f"Bearer {api_key}"}
                )
                if auth_res.status_code != 200:
                    latency_ms = int((time.perf_counter() - start_time) * 1000)
                    return VerifyLLMCredentialsResponse(
                        success=False,
                        models=[],
                        error=f"OpenRouter API key verification failed: {auth_res.text}",
                        latency_ms=latency_ms,
                    )
                
                # Fetch models
                models_res = await http_client.get("https://openrouter.ai/api/v1/models")
                if models_res.status_code != 200:
                    latency_ms = int((time.perf_counter() - start_time) * 1000)
                    return VerifyLLMCredentialsResponse(
                        success=False,
                        models=[],
                        error="Failed to fetch models list from OpenRouter",
                        latency_ms=latency_ms,
                    )
                
                all_models = [m["id"] for m in models_res.json()["data"]]
                if provider == "deepseek":
                    models = [m for m in all_models if "deepseek" in m.lower()]
                elif provider == "kimi":
                    models = [m for m in all_models if "kimi" in m.lower() or "moonshot" in m.lower()]
                else:
                    models = all_models
                test_output = "YES"
        else:
            return VerifyLLMCredentialsResponse(
                success=False,
                models=[],
                error=f"Unsupported provider: '{provider}'"
            )

        # Deduplicate and sort models
        models = sorted(list(set(models)))
        latency_ms = max(1, int((time.perf_counter() - start_time) * 1000))
        
        # Save verified credential to DB if requested and not just testing an existing saved key
        if payload.save and not is_saved_key_test:
            default_m = models[0] if models else "default"
            try:
                update_user_llm_credentials(
                    current_user.id,
                    LLMCredentialsUpdate(
                        provider=norm_prov,
                        model=default_m,
                        api_key=api_key,
                        base_url=base_url
                    )
                )
                logger.info(f"Verified & saved encrypted API key for user {current_user.id}, provider={norm_prov}")
            except Exception as save_err:
                logger.warning(f"Could not auto-save verified credential: {save_err}")

        # Ensure test_output is a valid string even in unit test mocks
        final_test_output = test_output if isinstance(test_output, str) else "YES"

        return VerifyLLMCredentialsResponse(
            success=True,
            models=models,
            latency_ms=latency_ms,
            test_output=final_test_output,
        )

    except Exception as e:
        latency_ms = max(1, int((time.perf_counter() - start_time) * 1000))
        logger.exception("LLM Key verification failed")
        return VerifyLLMCredentialsResponse(
            success=False,
            models=[],
            error=str(e),
            latency_ms=latency_ms,
        )


@router.put("/users/{user_id}/permissions", response_model=UserResponse)
def update_permissions(user_id: str, payload: PermissionsUpdate, current_user: CurrentUserDep):
    """Toggle a user's addition/deletion capabilities. Restricted to admins."""
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admin users can modify user permissions"
        )
    with get_db_session() as session:
        row = session.users.get_by_id(user_id)
        if not row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found"
            )
        row = session.users.update(user_id, {
            "can_add": int(payload.can_add),
            "can_delete": int(payload.can_delete)
        })
        return UserResponse(
            id=row["id"],
            email=row["email"],
            is_admin=bool(row["is_admin"]),
            can_add=bool(row["can_add"]),
            can_delete=bool(row["can_delete"])
        )

class GoogleLoginRequest(BaseModel):
    email: str | None = None
    token: str | None = None

class LinkGoogleRequest(BaseModel):
    google_email: str
    token: str | None = None

class InviteMemberRequest(BaseModel):
    email: str
    role: Optional[str] = "member"

@router.post("/google-login", response_model=AuthResponse, dependencies=[Depends(rate_limit("auth_google_login", max_requests=20, window_seconds=60))])
def google_login(payload: GoogleLoginRequest):
    """Sign in or sign up via verified Google / Supabase OAuth token."""
    verified_email = _verify_supabase_oauth_token(payload.token)
    if payload.email and payload.email.strip().lower() != verified_email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token email does not match requested email.",
        )
    email = verified_email

    with get_db_session() as session:
        row = session.users.get_by_email(email)
        if not row:
            user_id = str(uuid.uuid4())
            pwd_hash = f"oauth_google_{uuid.uuid4()}"
            row = session.users.create(
                user_id=user_id,
                email=email,
                password_hash=pwd_hash,
                is_admin=0,
                can_add=1,
                can_delete=1
            )
        else:
            # Preserve any password the user created in Settings; only initialize oauth marker if blank
            existing_hash = str(row.get("password_hash") or "")
            if not existing_hash:
                try:
                    row = session.users.update(row["id"], {"password_hash": f"oauth_google_{uuid.uuid4()}"})
                except Exception:
                    pass

        user_id = row["id"]
        user_email = row["email"]
        is_admin = bool(row["is_admin"])
        can_add = bool(row.get("can_add", 1))
        can_delete = bool(row.get("can_delete", 1))

    token = create_jwt(user_id, user_email)
    user_data = UserResponse(
        id=user_id,
        email=user_email,
        is_admin=is_admin,
        can_add=can_add,
        can_delete=can_delete
    )
    session_data = SessionResponse(access_token=token, user=user_data)
    return AuthResponse(session=session_data, user=user_data)


@router.post("/link-google")
def link_google(payload: LinkGoogleRequest, current_user: CurrentUserDep):
    """Link current account with a verified Google email (requires verified Supabase OAuth token)."""
    google_email = payload.google_email.strip().lower()
    if not google_email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google email cannot be empty"
        )

    verified_email = _verify_supabase_oauth_token(payload.token)
    if verified_email != google_email:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Verified Google token email does not match requested google_email.",
        )

    user_email = current_user.email or ""

    with get_db_session() as session:
        existing_user = session.users.get_by_email(google_email)
        if existing_user and existing_user["id"] != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This Google email is already associated with another account.",
            )

        session.users.update(current_user.id, {"email": google_email})

    return {
        "status": "success",
        "message": f"Account {user_email} successfully linked with Google account ({google_email}).",
        "user_id": current_user.id,
        "google_email": google_email,
    }


@router.get("/workspaces", response_model=list[WorkspaceResponse])
def list_workspaces(current_user: CurrentUserDep):
    """List available workspaces for the current user based on membership."""
    with get_db_session() as session:
        # Fast direct query based on user's membership
        member_rows = session.workspaces.list_for_user(current_user.email)
        valid_rows = [
            r for r in member_rows
            if r["id"] not in ("QA", "TEST") or current_user.email.lower() == "test@test.com"
        ]

        if valid_rows:
            return [WorkspaceResponse(id=r["id"], name=r["name"]) for r in valid_rows]

        # If user has no workspaces assigned, auto-provision a unique personal workspace for them
        user_prefix = current_user.email.split("@")[0].upper()
        personal_ws_id = f"ws_{uuid.uuid4().hex[:12]}"
        personal_ws_name = f"{user_prefix}'S WORKSPACE"
        try:
            session.workspaces.create(workspace_id=personal_ws_id, name=personal_ws_name)
            if hasattr(session, "conn") and session.conn:
                cursor = session.conn.cursor()
                m_id = str(uuid.uuid4())
                if is_postgres_session(session):
                    cursor.execute("UPDATE workspaces SET created_by = %s WHERE id = %s;", (current_user.email.lower(), personal_ws_id))
                    cursor.execute(
                        "INSERT INTO workspace_memberships (id, workspace_id, user_email, role) VALUES (%s, %s, %s, 'owner') ON CONFLICT DO NOTHING;",
                        (m_id, personal_ws_id, current_user.email.lower())
                    )
                else:
                    cursor.execute("UPDATE workspaces SET created_by = ? WHERE id = ?;", (current_user.email.lower(), personal_ws_id))
                    cursor.execute(
                        "INSERT OR IGNORE INTO workspace_memberships (id, workspace_id, user_email, role) VALUES (?, ?, ?, 'owner');",
                        (m_id, personal_ws_id, current_user.email.lower())
                    )
            return [WorkspaceResponse(id=personal_ws_id, name=personal_ws_name)]
        except Exception as e:
            logger.error(f"Failed to auto-create personal workspace: {e}")
            return []


@router.post("/workspaces", response_model=WorkspaceResponse, status_code=status.HTTP_201_CREATED)
def create_workspace(payload: WorkspaceCreate, current_user: CurrentUserDep):
    """Create a new workspace with a unique UUID hash ID and add creator as owner."""
    display_name = payload.name.strip()
    if not display_name or display_name.upper() in ("QA", "TEST"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid workspace name"
        )
    
    # Generate unique workspace ID (UUID-based hash string) to allow duplicate display names across different users
    workspace_id = f"ws_{uuid.uuid4().hex[:12]}"
    with get_db_session() as session:
        session.workspaces.create(workspace_id=workspace_id, name=display_name)

        # Set created_by for ownership tracking
        try:
            if hasattr(session, "conn") and session.conn:
                cursor = session.conn.cursor()
                if is_postgres_session(session):
                    cursor.execute("UPDATE workspaces SET created_by = %s WHERE id = %s;", (current_user.email.lower(), workspace_id))
                else:
                    cursor.execute("UPDATE workspaces SET created_by = ? WHERE id = ?;", (current_user.email.lower(), workspace_id))
        except Exception:
            pass

        # Add creator as 'owner' member
        try:
            if hasattr(session, "conn") and session.conn:
                cursor = session.conn.cursor()
                m_id = str(uuid.uuid4())
                if is_postgres_session(session):
                    cursor.execute(
                        "INSERT INTO workspace_memberships (id, workspace_id, user_email, role) VALUES (%s, %s, %s, 'owner') ON CONFLICT DO NOTHING;",
                        (m_id, workspace_id, current_user.email.lower())
                    )
                else:
                    cursor.execute(
                        "INSERT OR IGNORE INTO workspace_memberships (id, workspace_id, user_email, role) VALUES (?, ?, ?, 'owner');",
                        (m_id, workspace_id, current_user.email.lower())
                    )
        except Exception as e:
            logger.error(f"Failed to save workspace membership: {e}")

    return WorkspaceResponse(id=workspace_id, name=display_name)


@router.get("/workspaces/active", response_model=WorkspaceResponse)
def get_active_workspace_endpoint(current_user: CurrentUserDep, request: Request):
    """Resolve the current user's active workspace safely per-request."""
    active_id = resolve_user_workspace_id(current_user, request=request)
    return WorkspaceResponse(id=active_id, name=active_id)


@router.post("/workspaces/active", response_model=WorkspaceResponse)
def set_active_workspace_endpoint(payload: WorkspaceCreate, current_user: CurrentUserDep):
    """Validate membership in the requested workspace (never mutates global RAM across users)."""
    workspace_id = payload.name.strip()
    if not workspace_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Workspace name cannot be empty"
        )
    resolved = resolve_user_workspace_id(current_user, workspace_id=workspace_id)
    return WorkspaceResponse(id=resolved, name=resolved)


@router.get("/workspaces/{workspace_id}/members")
def list_workspace_members(workspace_id: str, current_user: CurrentUserDep):
    """List members for a workspace. Only workspace members can view the member list."""
    ws_id = workspace_id.strip()
    with get_db_session() as session:
        # Verify caller is a member of this workspace
        _require_workspace_member(session, ws_id, current_user.email)

        member_rows = []
        try:
            if hasattr(session, "conn") and session.conn:
                cursor = session.conn.cursor()
                if is_postgres_session(session):
                    cursor.execute(
                        "SELECT wm.user_email, wm.role, wm.status FROM workspace_memberships wm WHERE LOWER(wm.workspace_id) = LOWER(%s);",
                        (ws_id,)
                    )
                else:
                    cursor.execute(
                        "SELECT wm.user_email, wm.role, wm.status FROM workspace_memberships wm WHERE LOWER(wm.workspace_id) = LOWER(?);",
                        (ws_id,)
                    )
                for r in cursor.fetchall():
                    if isinstance(r, (list, tuple)):
                        email_val = r[0]
                        role_val = r[1] if len(r) > 1 else "member"
                        status_val = r[2] if len(r) > 2 else "active"
                    elif hasattr(r, "keys"):
                        email_val = r["user_email"]
                        role_val = r["role"] if "role" in r.keys() else "member"
                        status_val = r["status"] if "status" in r.keys() else "active"
                    else:
                        email_val = str(r[0])
                        role_val = "member"
                        status_val = "active"
                    member_rows.append({
                        "email": str(email_val).lower(),
                        "role": (role_val or "member").lower(),
                        "status": (status_val or "active").lower()
                    })
        except Exception as e:
            logger.warning(f"Error reading workspace members: {e}")

        # Enrich with user details using targeted IN-clause lookup (never scan entire users table)
        member_emails = [m["email"] for m in member_rows]
        matched_users = session.users.list_by_emails(member_emails) if member_emails else []
        user_map = {}
        for u in matched_users:
            u_dict = dict(u) if hasattr(u, "keys") else (u if isinstance(u, dict) else {})
            if "email" in u_dict and u_dict["email"]:
                user_map[u_dict["email"].lower()] = u_dict

        members = []
        for m in member_rows:
            u = user_map.get(m["email"])
            role_label = "Owner" if m["role"] == "owner" else ("Admin" if m["role"] == "admin" else "Member")
            status_label = "Active" if (m["status"] == "active" or m["role"] == "owner") else "Pending Acceptance"
            members.append({
                "id": u.get("id", "") if u else "",
                "email": m["email"],
                "is_admin": m["role"] in ("owner", "admin"),
                "can_add": bool(u.get("can_add", 0)) if u else False,
                "can_delete": bool(u.get("can_delete", 0)) if u else False,
                "role": role_label,
                "status": status_label
            })
        return members


@router.post("/workspaces/{workspace_id}/invite")
def invite_to_workspace(workspace_id: str, payload: InviteMemberRequest, current_user: CurrentUserDep):
    """Invite a Google / team email to join a workspace (Workspace owner/admin only)."""
    ws_id = workspace_id.strip()
    with get_db_session() as session:
        _require_workspace_admin(session, ws_id, current_user.email)
    invite_email = payload.email.strip().lower()
    target_role = (payload.role or "member").strip().lower()
    if target_role not in ("admin", "member"):
        target_role = "member"

    if not invite_email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email cannot be empty"
        )
    
    with get_db_session() as session_inner:
        # Add to workspace_memberships with specified role
        try:
            if hasattr(session_inner, "conn") and session_inner.conn:
                cursor = session_inner.conn.cursor()
                m_id = str(uuid.uuid4())
                if is_postgres_session(session_inner):
                    cursor.execute(
                        """INSERT INTO workspace_memberships (id, workspace_id, user_email, role, status)
                           VALUES (%s, %s, %s, %s, 'pending')
                           ON CONFLICT (workspace_id, user_email) DO UPDATE SET role = EXCLUDED.role, status = 'pending';""",
                        (m_id, ws_id, invite_email, target_role)
                    )
                else:
                    cursor.execute(
                        """INSERT INTO workspace_memberships (id, workspace_id, user_email, role, status)
                           VALUES (?, ?, ?, ?, 'pending')
                           ON CONFLICT (workspace_id, user_email) DO UPDATE SET role = excluded.role, status = 'pending';""",
                        (m_id, ws_id, invite_email, target_role)
                    )
                session_inner.conn.commit()
        except Exception as e:
            logger.error(f"Failed to save workspace membership: {e}")

        # Ensure user account exists (with non-admin default flags)
        user_row = session_inner.users.get_by_email(invite_email)
        if not user_row:
            u_id = str(uuid.uuid4())
            pwd_hash = hash_password(str(uuid.uuid4()))
            session_inner.users.create(
                user_id=u_id,
                email=invite_email,
                password_hash=pwd_hash,
                is_admin=0,
                can_add=0,
                can_delete=0
            )

    # Dispatch email invitation to recipient's inbox (free SMTP / Resend)
    from app.services.email_service import send_workspace_invite_email
    email_sent = send_workspace_invite_email(invite_email, ws_id, current_user.email)

    app_url = os.environ.get("FRONTEND_URL", "http://localhost:5173").rstrip("/")
    invite_link = f"{app_url}/login?workspace={ws_id}&email={invite_email}"

    msg = f"Successfully invited {invite_email} to workspace {ws_id} as {target_role}."
    if email_sent:
        msg += " Invitation email sent to recipient's inbox."
    else:
        msg += " Membership recorded in workspace."

    return {
        "status": "success",
        "message": msg,
        "workspace_id": ws_id,
        "invited_email": invite_email,
        "role": target_role,
        "email_sent": email_sent,
        "invite_link": invite_link,
    }


@router.delete("/workspaces/{workspace_id}/members/{email}")
def remove_workspace_member(workspace_id: str, email: str, current_user: CurrentUserDep):
    """Remove a member from the workspace (Workspace owner/admin only)."""
    ws_id = workspace_id.strip()
    target_email = email.strip().lower()

    if target_email == current_user.email.lower():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot remove yourself from the workspace."
        )

    with get_db_session() as session:
        _require_workspace_admin(session, ws_id, current_user.email)
        try:
            if hasattr(session, "conn") and session.conn:
                cursor = session.conn.cursor()
                if is_postgres_session(session):
                    cursor.execute(
                        "DELETE FROM workspace_memberships WHERE LOWER(workspace_id) = LOWER(%s) AND LOWER(user_email) = %s AND role != 'owner';",
                        (ws_id, target_email)
                    )
                else:
                    cursor.execute(
                        "DELETE FROM workspace_memberships WHERE LOWER(workspace_id) = LOWER(?) AND LOWER(user_email) = ? AND role != 'owner';",
                        (ws_id, target_email)
                    )
                session.conn.commit()
        except Exception as e:
            logger.error(f"Failed to remove workspace member: {e}")
            raise HTTPException(status_code=500, detail="Failed to remove member")

    return {"status": "success", "message": f"Removed {target_email} from workspace."}


@router.get("/invitations/pending")
def list_pending_invitations(current_user: CurrentUserDep):
    """List pending invitations for the current user. Called strictly on-demand."""
    invitations = []
    with get_db_session() as session:
        try:
            if hasattr(session, "conn") and session.conn:
                cursor = session.conn.cursor()
                if is_postgres_session(session):
                    cursor.execute(
                        """SELECT wm.workspace_id, w.name, wm.role, wm.created_at
                           FROM workspace_memberships wm
                           JOIN workspaces w ON LOWER(w.id) = LOWER(wm.workspace_id)
                           WHERE LOWER(wm.user_email) = %s AND wm.status = 'pending';""",
                        (current_user.email.lower(),)
                    )
                else:
                    cursor.execute(
                        """SELECT wm.workspace_id, w.name, wm.role, wm.created_at
                           FROM workspace_memberships wm
                           JOIN workspaces w ON LOWER(w.id) = LOWER(wm.workspace_id)
                           WHERE LOWER(wm.user_email) = ? AND wm.status = 'pending';""",
                        (current_user.email.lower(),)
                    )
                for r in cursor.fetchall():
                    if isinstance(r, (list, tuple)):
                        invitations.append({
                            "workspace_id": r[0],
                            "workspace_name": r[1],
                            "role": r[2] or "member",
                            "created_at": str(r[3]) if len(r) > 3 else ""
                        })
                    else:
                        invitations.append({
                            "workspace_id": r["workspace_id"],
                            "workspace_name": r["name"],
                            "role": r["role"] or "member",
                            "created_at": str(r["created_at"]) if "created_at" in r.keys() else ""
                        })
        except Exception as e:
            logger.warning(f"Error fetching pending invitations: {e}")
    return invitations


@router.post("/workspaces/{workspace_id}/accept")
def accept_workspace_invitation(workspace_id: str, current_user: CurrentUserDep):
    """Accept a pending workspace invitation."""
    ws_id = workspace_id.strip()
    with get_db_session() as session:
        try:
            if hasattr(session, "conn") and session.conn:
                cursor = session.conn.cursor()
                if is_postgres_session(session):
                    cursor.execute(
                        "UPDATE workspace_memberships SET status = 'active' WHERE LOWER(workspace_id) = LOWER(%s) AND LOWER(user_email) = %s;",
                        (ws_id, current_user.email.lower())
                    )
                else:
                    cursor.execute(
                        "UPDATE workspace_memberships SET status = 'active' WHERE LOWER(workspace_id) = LOWER(?) AND LOWER(user_email) = ?;",
                        (ws_id, current_user.email.lower())
                    )
                session.conn.commit()
        except Exception as e:
            logger.error(f"Failed to accept invitation: {e}")
            raise HTTPException(status_code=500, detail="Failed to accept invitation")
    return {"status": "success", "message": f"Successfully joined workspace {ws_id}."}


@router.post("/workspaces/{workspace_id}/decline")
def decline_workspace_invitation(workspace_id: str, current_user: CurrentUserDep):
    """Decline and remove a pending workspace invitation."""
    ws_id = workspace_id.strip()
    with get_db_session() as session:
        try:
            if hasattr(session, "conn") and session.conn:
                cursor = session.conn.cursor()
                if is_postgres_session(session):
                    cursor.execute(
                        "DELETE FROM workspace_memberships WHERE LOWER(workspace_id) = LOWER(%s) AND LOWER(user_email) = %s AND status = 'pending';",
                        (ws_id, current_user.email.lower())
                    )
                else:
                    cursor.execute(
                        "DELETE FROM workspace_memberships WHERE LOWER(workspace_id) = LOWER(?) AND LOWER(user_email) = ? AND status = 'pending';",
                        (ws_id, current_user.email.lower())
                    )
                session.conn.commit()
        except Exception as e:
            logger.error(f"Failed to decline invitation: {e}")
            raise HTTPException(status_code=500, detail="Failed to decline invitation")
    return {"status": "success", "message": f"Invitation to {ws_id} declined."}


class KeyPreferenceRequest(BaseModel):
    preference: str  # 'USE_PERSONAL_IF_AVAILABLE' | 'USE_WORKSPACE_ONLY' | 'ALWAYS_PERSONAL'


@router.get("/user/key-preference")
def get_user_key_preference(current_user: CurrentUserDep):
    with get_db_session() as session:
        u = session.users.get_by_id(current_user.id)
        pref = "USE_PERSONAL_IF_AVAILABLE"
        if u:
            if isinstance(u, dict):
                pref = u.get("llm_key_preference") or pref
            else:
                pref = getattr(u, "llm_key_preference", None) or pref
        return {"preference": pref}


@router.put("/user/key-preference")
def update_user_key_preference(payload: KeyPreferenceRequest, current_user: CurrentUserDep):
    pref = payload.preference.strip()
    if pref not in ("USE_PERSONAL_IF_AVAILABLE", "USE_WORKSPACE_ONLY", "ALWAYS_PERSONAL"):
        raise HTTPException(status_code=400, detail="Invalid preference value")

    with get_db_session() as session:
        try:
            if hasattr(session, "conn") and session.conn:
                cursor = session.conn.cursor()
                if is_postgres_session(session):
                    cursor.execute("UPDATE users SET llm_key_preference = %s WHERE id = %s;", (pref, current_user.id))
                else:
                    cursor.execute("UPDATE users SET llm_key_preference = ? WHERE id = ?;", (pref, current_user.id))
                session.commit()
        except Exception as e:
            logger.error(f"Failed to update key preference: {e}")
            raise HTTPException(status_code=500, detail="Failed to save preference")

    return {"status": "success", "preference": pref}


class WorkspaceLLMCredentialUpdate(BaseModel):
    provider: str
    api_key: str
    model: Optional[str] = None
    base_url: Optional[str] = None


@router.get("/workspaces/{workspace_id}/llm-credentials")
def list_workspace_llm_credentials(workspace_id: str, current_user: CurrentUserDep):
    ws_id = workspace_id.strip()
    credentials = []
    with get_db_session() as session:
        # Verify user is a member of this workspace
        _require_workspace_member(session, ws_id, current_user.email)
        try:
            if hasattr(session, "conn") and session.conn:
                cursor = session.conn.cursor()
                if is_postgres_session(session):
                    cursor.execute(
                        "SELECT id, provider, api_key_encrypted, model, base_url, updated_at FROM workspace_llm_credentials WHERE workspace_id = %s;",
                        (ws_id,)
                    )
                else:
                    cursor.execute(
                        "SELECT id, provider, api_key_encrypted, model, base_url, updated_at FROM workspace_llm_credentials WHERE workspace_id = ?;",
                        (ws_id,)
                    )
                for row in cursor.fetchall():
                    prov = row[1] if isinstance(row, (list, tuple)) else row["provider"]
                    enc = row[2] if isinstance(row, (list, tuple)) else row["api_key_encrypted"]
                    mod = row[3] if isinstance(row, (list, tuple)) else row.get("model")
                    base = row[4] if isinstance(row, (list, tuple)) else row.get("base_url")
                    
                    from app.core.llm_credentials import decrypt_api_key
                    raw_key = decrypt_api_key(enc) if enc else ""
                    masked = (raw_key[:6] + "..." + raw_key[-4:]) if len(raw_key) > 10 else ("***" if raw_key else "")
                    
                    credentials.append({
                        "provider": prov,
                        "is_configured": bool(raw_key),
                        "masked_key": masked,
                        "model": mod,
                        "base_url": base
                    })
        except Exception as e:
            logger.warning(f"Error fetching workspace credentials: {e}")
    return {"workspace_id": ws_id, "credentials": credentials}


@router.post("/workspaces/{workspace_id}/llm-credentials/verify", dependencies=[Depends(rate_limit("llm_verify_ws", max_requests=15, window_seconds=60))])
def verify_and_save_workspace_llm_credential(workspace_id: str, payload: WorkspaceLLMCredentialUpdate, current_user: CurrentUserDep):
    ws_id = workspace_id.strip()

    # Verify user is a workspace owner or admin
    with get_db_session() as session:
        _require_workspace_admin(session, ws_id, current_user.email)
    provider = payload.provider.strip().lower()
    raw_key = payload.api_key.strip()
    
    from app.core.llm_credentials import verify_provider_api_key, encrypt_api_key
    ok, err = verify_provider_api_key(provider, raw_key, payload.model, payload.base_url)
    if not ok:
        raise HTTPException(status_code=400, detail=err or "API Key verification failed.")
    
    encrypted = encrypt_api_key(raw_key)
    c_id = str(uuid.uuid4())
    
    with get_db_session() as session:
        try:
            if hasattr(session, "conn") and session.conn:
                cursor = session.conn.cursor()
                if is_postgres_session(session):
                    cursor.execute(
                        """
                        INSERT INTO workspace_llm_credentials (id, workspace_id, provider, api_key_encrypted, model, base_url, updated_at)
                        VALUES (%s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
                        ON CONFLICT (workspace_id, provider) 
                        DO UPDATE SET api_key_encrypted = EXCLUDED.api_key_encrypted, model = EXCLUDED.model, base_url = EXCLUDED.base_url, updated_at = CURRENT_TIMESTAMP;
                        """,
                        (c_id, ws_id, provider, encrypted, payload.model, payload.base_url)
                    )
                else:
                    cursor.execute(
                        """
                        INSERT INTO workspace_llm_credentials (id, workspace_id, provider, api_key_encrypted, model, base_url, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                        ON CONFLICT(workspace_id, provider) 
                        DO UPDATE SET api_key_encrypted = excluded.api_key_encrypted, model = excluded.model, base_url = excluded.base_url, updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now');
                        """,
                        (c_id, ws_id, provider, encrypted, payload.model, payload.base_url)
                    )
                session.commit()
        except Exception as e:
            logger.error(f"Failed to save workspace credential: {e}")
            raise HTTPException(status_code=500, detail="Failed to save workspace credential")
            
    return {"status": "success", "message": f"Successfully verified and saved workspace {provider} key."}


