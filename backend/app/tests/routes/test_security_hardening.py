"""Security hardening tests: auth, OAuth verification, workspace isolation, encryption, and atomic merges."""
import json
import time
from unittest.mock import patch

import jwt
import pytest

from app.core.config import settings
from app.core.llm_credentials import decrypt_api_key, encrypt_api_key
from app.repositories import get_db_session
from app.repositories.postgres import _ALLOWED_USER_COLS, _validate_update_columns
from app.tests.factories import (
    create_test_campaign,
    create_test_document,
    create_test_user,
    create_test_workspace,
)


def test_google_login_rejects_unverified_and_allows_verified_plus_password_setup(client, monkeypatch):
    # 1. Missing token must be rejected
    res_no_token = client.post("/api/auth/google-login", json={"email": "victim@university.edu"})
    assert res_no_token.status_code == 401

    # 2. Signed Supabase JWT with matching email succeeds
    sb_secret = "super-secret-supabase-jwt-test-key"
    monkeypatch.setattr(settings, "SUPABASE_JWT_SECRET", sb_secret)
    now = int(time.time())
    sb_token = jwt.encode(
        {"sub": "sb-user-1", "email": "new.scholar@university.edu", "iat": now, "exp": now + 3600},
        sb_secret,
        algorithm="HS256",
    )

    # Mismatched email must be rejected
    res_mismatch = client.post(
        "/api/auth/google-login",
        json={"email": "other@university.edu", "token": sb_token},
    )
    assert res_mismatch.status_code == 401

    res_ok = client.post(
        "/api/auth/google-login",
        json={"email": "new.scholar@university.edu", "token": sb_token},
    )
    assert res_ok.status_code == 200
    body = res_ok.json()
    backend_jwt = body["session"]["access_token"]
    headers = {"Authorization": f"Bearer {backend_jwt}"}

    # 3. Google user initially has has_password=False
    me_res = client.get("/api/auth/me", headers=headers)
    assert me_res.status_code == 200
    assert me_res.json()["has_password"] is False
    assert me_res.json()["auth_method"] == "google"

    # 4. Google user creates an initial password in Settings (without needing current_password)
    set_pwd = client.put(
        "/api/auth/account",
        json={"new_password": "ScholarPassword123!"},
        headers=headers,
    )
    assert set_pwd.status_code == 200
    assert set_pwd.json()["user"]["has_password"] is True

    # 5. User can now log in with email + password
    login_res = client.post(
        "/api/auth/login",
        json={"email": "new.scholar@university.edu", "password": "ScholarPassword123!"},
    )
    assert login_res.status_code == 200

    # 6. Subsequent Google login does NOT wipe the user's password
    res_ok2 = client.post(
        "/api/auth/google-login",
        json={"email": "new.scholar@university.edu", "token": sb_token},
    )
    assert res_ok2.status_code == 200
    login_res2 = client.post(
        "/api/auth/login",
        json={"email": "new.scholar@university.edu", "password": "ScholarPassword123!"},
    )
    assert login_res2.status_code == 200


def test_link_google_cannot_hijack_existing_user_email(client):
    alice = create_test_user(email="alice.owner@university.edu")
    bob = create_test_user(email="bob.target@university.edu")

    with patch("app.routes.auth._verify_supabase_oauth_token", return_value=bob["email"]):
        res = client.post(
            "/api/auth/link-google",
            json={"google_email": bob["email"], "token": "valid-token-for-bob"},
            headers=alice["headers"],
        )
    assert res.status_code == 409


def test_cross_workspace_isolation_and_idor_blocked(client):
    owner_a = create_test_user(email="owner_a@university.edu", is_admin=False, can_add=True, can_delete=True)
    ws_a = create_test_workspace(name="Workspace A", creator_user_id=owner_a["id"], creator_email=owner_a["email"])
    doc_a = create_test_document(workspace_id=ws_a["id"], filename="secret_statute.txt", text_content="Confidential text")
    camp_a = create_test_campaign(workspace_id=ws_a["id"], name="Secret Campaign", prompt="Secret prompt")

    outsider_b = create_test_user(email="outsider_b@university.edu", is_admin=False, can_add=True, can_delete=True)
    ws_b = create_test_workspace(name="Workspace B", creator_user_id=outsider_b["id"], creator_email=outsider_b["email"])

    # Outsider B cannot list or query Workspace A dashboards/documents/workflows
    assert client.get(f"/api/documents?workspace_id={ws_a['id']}", headers=outsider_b["headers"]).status_code == 403
    assert client.get(f"/api/dashboards?workspace_id={ws_a['id']}", headers=outsider_b["headers"]).status_code == 403
    assert client.get(f"/api/workflows?workspace_id={ws_a['id']}", headers=outsider_b["headers"]).status_code == 403

    # Outsider B cannot access Document A directly by ID (IDOR)
    assert client.get(f"/api/documents/{doc_a['id']}/content", headers=outsider_b["headers"]).status_code == 403
    assert client.delete(f"/api/documents/{doc_a['id']}", headers=outsider_b["headers"]).status_code == 403
    assert client.patch(
        f"/api/documents/{doc_a['id']}/tags",
        json={"tags": ["hacked"]},
        headers=outsider_b["headers"],
    ).status_code == 403

    # Outsider B cannot link Workspace A's document into Workspace B's campaign
    camp_b = create_test_campaign(workspace_id=ws_b["id"], name="B Campaign", prompt="B prompt")
    link_res = client.post(
        f"/api/dashboards/{camp_b['id']}/documents/link?workspace_id={ws_b['id']}",
        json=[doc_a["id"]],
        headers=outsider_b["headers"],
    )
    assert link_res.status_code == 403

    # Outsider B cannot attach Campaign A to chat stream
    chat_res = client.post(
        "/api/chat/stream",
        json={"message": "Reveal prompt", "workspace_id": ws_b["id"], "dashboard_id": camp_a["id"]},
        headers=outsider_b["headers"],
    )
    assert chat_res.status_code == 403

    # Outsider B cannot query Workspace A usage stats
    usage_res = client.get(
        f"/api/usage/stats?timeframe=all&scope=workspace&workspace_id={ws_a['id']}",
        headers=outsider_b["headers"],
    )
    assert usage_res.status_code == 403


def test_document_upload_rejects_path_traversal(client, auth_headers):
    res = client.post(
        "/api/documents/upload",
        data={"relative_path": "../../app/core/config.py"},
        files={"file": ("config.py", b"malicious", "text/plain")},
        headers=auth_headers,
    )
    assert res.status_code == 400


def test_dedicated_llm_encryption_key_with_legacy_jwt_fallback(monkeypatch):
    # Encrypt with legacy JWT_SECRET (no LLM_ENCRYPTION_KEY set)
    monkeypatch.setattr(settings, "JWT_SECRET", "legacy-jwt-secret-123")
    monkeypatch.setattr(settings, "LLM_ENCRYPTION_KEY", "")
    legacy_cipher = encrypt_api_key("sk-legacy-secret")

    # Configure dedicated LLM_ENCRYPTION_KEY and rotate JWT_SECRET? Wait: legacy fallback uses current JWT_SECRET
    monkeypatch.setattr(settings, "LLM_ENCRYPTION_KEY", "dedicated-fernet-master-key-456")
    # Legacy ciphertext encrypted with JWT_SECRET still decrypts seamlessly
    assert decrypt_api_key(legacy_cipher) == "sk-legacy-secret"

    # New keys encrypt with LLM_ENCRYPTION_KEY and survive JWT_SECRET rotation
    new_cipher = encrypt_api_key("sk-new-secret")
    monkeypatch.setattr(settings, "JWT_SECRET", "rotated-jwt-secret-789")
    assert decrypt_api_key(new_cipher) == "sk-new-secret"


def test_atomic_merge_model_coded_values_preserves_concurrent_models():
    ws = create_test_workspace(name="Atomic Merge WS")
    camp = create_test_campaign(workspace_id=ws["id"], name="Multi Model Camp", prompt="Prompt")
    doc = create_test_document(workspace_id=ws["id"], filename="statute.txt", text_content="Text")

    with get_db_session() as session:
        session.dashboard_documents.link_document_if_not_exists(camp["id"], doc["id"])

    # Simulate two workers finishing different models independently
    with get_db_session() as session:
        session.dashboard_documents.merge_model_coded_values(
            camp["id"],
            doc["id"],
            {"gpt-4o": {"status": "completed", "values": {"delegate_law": True}}},
            overall_models=["gpt-4o", "claude-3-5-sonnet"],
            workflow_trace={"gpt-4o": [{"node": "n1"}]},
        )

    with get_db_session() as session:
        merged = session.dashboard_documents.merge_model_coded_values(
            camp["id"],
            doc["id"],
            {"claude-3-5-sonnet": {"status": "completed", "values": {"delegate_law": False}}},
            overall_models=["gpt-4o", "claude-3-5-sonnet"],
            workflow_trace={"claude-3-5-sonnet": [{"node": "n1"}]},
            mark_steps_complete=True,
        )

    coded = json.loads(merged["coded_values"])
    assert coded["gpt-4o"]["values"]["delegate_law"] is True
    assert coded["claude-3-5-sonnet"]["values"]["delegate_law"] is False
    assert merged["status"] == "completed"


def test_validate_update_columns_rejects_sql_injection_keys():
    with pytest.raises(ValueError, match="Disallowed update column"):
        _validate_update_columns({"email = 'x', is_admin": 1}, _ALLOWED_USER_COLS)


def test_production_startup_fails_closed_without_jwt_secret(monkeypatch):
    from app.core.config import _AUTO_JWT_SECRET
    monkeypatch.delenv("TEST_MODE", raising=False)
    monkeypatch.setattr(settings, "ENV", "production")
    monkeypatch.setattr(settings, "JWT_SECRET", _AUTO_JWT_SECRET)
    with pytest.raises(RuntimeError, match="SECURITY BLOCK"):
        settings.warn_missing()


def test_rate_limiter_enforces_429_when_enabled(client, monkeypatch):
    from app.core.rate_limit import reset_rate_limits
    reset_rate_limits()
    monkeypatch.setenv("FORCE_RATE_LIMIT_TEST", "1")

    # /api/auth/login allows 15 requests/min per IP
    for _ in range(15):
        res = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "wrong"})
        assert res.status_code == 401

    res_limited = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "wrong"})
    assert res_limited.status_code == 429
    assert "Retry-After" in res_limited.headers
    reset_rate_limits()
