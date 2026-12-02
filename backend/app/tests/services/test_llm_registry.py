from unittest.mock import patch

from app.core.request_context import set_current_user_id
from app.core.workspace import set_active_workspace
from app.llm.registry import get_llm_for_model
from app.tests.factories import create_test_user, create_test_workspace, save_test_llm_key


def test_get_llm_for_model_uses_primary_model_from_multi_model_string():
    with patch("app.llm.registry._get_request_llm_credentials", return_value=None), \
         patch("app.llm.registry._raise_if_server_fallback_disabled"), \
         patch("app.llm.registry._build_service_for_provider", return_value="sentinel") as mock_build:
        result = get_llm_for_model("gemini-1.5-flash,gpt-4o-mini")

    assert result == "sentinel"
    mock_build.assert_called_once_with("gemini", "gemini-1.5-flash", user_creds=None)


def test_get_llm_for_model_routing():
    from app.llm.registry import _classify_model, _resolve_openrouter_model

    # Gemini model classification remains native gemini
    assert _classify_model("gemini-1.5-flash") == "gemini"
    assert _classify_model("gemini-3.5-pro") == "gemini"

    # Direct OpenAI and Anthropic models classify to their native provider
    assert _classify_model("gpt-4o-mini") == "openai"
    assert _classify_model("gpt-5.4-nano") == "openai"
    assert _classify_model("claude-3-5-sonnet") == "anthropic"

    # Namespaced or third-party models route via openrouter
    assert _classify_model("openai/gpt-5.4-nano") == "openrouter"
    assert _classify_model("deepseek-chat") == "openrouter"

    # Model resolution to OpenRouter namespace
    assert _resolve_openrouter_model("gpt-4o-mini") == "openai/gpt-4o-mini"
    assert _resolve_openrouter_model("claude-3-5-sonnet") == "anthropic/claude-3.5-sonnet"
    assert _resolve_openrouter_model("deepseek-chat") == "deepseek/deepseek-chat"


def test_get_llm_for_model_routes_gpt_to_openai():
    with patch("app.llm.registry._get_request_llm_credentials", return_value=None), \
         patch("app.llm.registry._raise_if_server_fallback_disabled"), \
         patch("app.llm.registry._build_service_for_provider", return_value="sentinel") as mock_build:
        result = get_llm_for_model("gpt-4o-mini")

    assert result == "sentinel"
    mock_build.assert_called_once_with("openai", "gpt-4o-mini", user_creds=None)


def test_get_llm_for_model_uses_personal_openai_key_directly():
    user = create_test_user()
    save_test_llm_key(provider="openai", api_key="sk-personal-openai-test", user_id=user["id"])

    set_current_user_id(user["id"])
    set_active_workspace(None)
    try:
        service = get_llm_for_model("gpt-5.4-nano")
        assert service.provider_name == "openai"
        assert service.model == "gpt-5.4-nano"
    finally:
        set_current_user_id(None)
        set_active_workspace(None)


def test_get_llm_for_model_uses_workspace_openai_key_fallback():
    user = create_test_user()
    ws = create_test_workspace(creator_user_id=user["id"], creator_email=user["email"])
    save_test_llm_key(provider="openai", api_key="sk-workspace-openai-test", workspace_id=ws["id"])

    set_current_user_id(user["id"])
    set_active_workspace(ws["id"])
    try:
        service = get_llm_for_model("gpt-5.4-nano")
        assert service.provider_name == "openai"
        assert service.model == "gpt-5.4-nano"
    finally:
        set_current_user_id(None)
        set_active_workspace(None)


def test_get_llm_for_model_falls_back_to_openrouter_when_only_openrouter_key_configured():
    user = create_test_user()
    save_test_llm_key(provider="openrouter", api_key="sk-or-test-key", user_id=user["id"])

    set_current_user_id(user["id"])
    set_active_workspace(None)
    try:
        service = get_llm_for_model("gpt-5.4-nano")
        assert service.provider_name == "openrouter"
        assert service.model == "openai/gpt-5.4-nano"
    finally:
        set_current_user_id(None)
        set_active_workspace(None)


def test_get_llm_for_model_uses_anthropic_key_or_falls_back_to_openrouter():
    user = create_test_user()
    save_test_llm_key(provider="anthropic", api_key="sk-ant-test-key", user_id=user["id"])

    set_current_user_id(user["id"])
    set_active_workspace(None)
    try:
        service = get_llm_for_model("claude-3-5-haiku-latest")
        assert service.provider_name == "anthropic"
        assert service.model == "claude-3-5-haiku-latest"
    finally:
        set_current_user_id(None)
        set_active_workspace(None)

    user2 = create_test_user()
    save_test_llm_key(provider="openrouter", api_key="sk-or-test-key-2", user_id=user2["id"])
    set_current_user_id(user2["id"])
    set_active_workspace(None)
    try:
        service2 = get_llm_for_model("claude-3-5-haiku-latest")
        assert service2.provider_name == "openrouter"
        assert service2.model == "anthropic/claude-3.5-haiku"
    finally:
        set_current_user_id(None)
        set_active_workspace(None)

