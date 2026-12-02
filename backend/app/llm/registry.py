"""LLMService: the single entry point used everywhere in the app.

`get_llm()` returns a process-wide singleton. The concrete provider is
chosen at first call based on `settings`.

Routing rules (hard rule, no exceptions):
  - model starts with "gemini-"         → Google Gemini API (GEMINI_API_KEY)
  - model starts with "claude-"         → Anthropic API (ANTHROPIC_API_KEY)
  - model starts with "gpt-" / "o1-" / "o3-" / "o4-" → OpenAI API (OPENAI_API_KEY)
  - everything else (deepseek, kimi, qwen, llama, etc.) → OpenRouter API (OPEN_ROUTER_API_KEY)

When per-user saved keys are present, the matching key for each provider
is fetched from `user_llm_credentials` instead of the server `.env`.
"""
from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Sequence

from pydantic import BaseModel

from app.core.config import settings
from app.core.llm_credentials import UserLLMCredentials, get_user_llm_credentials
from app.core.llm_resolver import resolve_llm_credentials
from app.core.request_context import get_current_user_id
from app.core.workspace import get_active_workspace
from app.llm.base import LLMProvider
from app.llm.tracing import get_tracer
from app.llm.types import LLMChunk, LLMMessage, LLMTool

logger = logging.getLogger(__name__)


from typing import Any
import uuid
from app.llm.types import LLMUsage

# ---------------------------------------------------------------------------
# Model pricing matrix per 1M tokens: (input cost per 1M, output cost per 1M)
# ---------------------------------------------------------------------------
PRICING_MAP = {
    # 1. Google Gemini
    "gemini-3.1-pro": (2.00, 12.00),
    "gemini-3.5-flash": (1.50, 9.00),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-3-flash": (0.50, 3.00),
    "gemini-1.5-flash": (0.075, 0.30),
    "gemini-1.5-pro": (3.50, 10.50),
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-pro": (1.25, 10.00),

    # 2. OpenAI
    "gpt-5.5-pro": (30.00, 180.00),
    "gpt-5.5": (5.00, 30.00),
    "gpt-5.4": (2.50, 15.00),
    "gpt-5.4-mini": (0.75, 4.50),
    "gpt-5.4-nano": (0.20, 1.25),
    "gpt-4.1": (2.00, 8.00),
    "gpt-4.1-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4-turbo": (10.00, 30.00),
    "o3-mini": (1.10, 4.40),
    "o4-mini": (1.10, 4.40),
    "o1-preview": (15.00, 60.00),
    "o1-mini": (3.00, 12.00),
    "o1": (15.00, 60.00),
    "o3": (10.00, 40.00),

    # 3. Anthropic Claude
    "claude-opus-4.8": (5.00, 25.00),
    "claude-sonnet-5": (3.00, 15.00),
    "claude-sonnet-4.6": (3.00, 15.00),
    "claude-sonnet-4-5": (3.00, 15.00),
    "claude-haiku-4.5": (1.00, 5.00),
    "claude-haiku-3-5": (0.80, 4.00),
    "claude-3-5-sonnet": (3.00, 15.00),
    "claude-3-5-haiku": (0.80, 4.00),
    "claude-3-opus": (15.00, 75.00),

    # 4. DeepSeek (via OpenRouter)
    "deepseek-v4-pro": (1.74, 3.48),
    "deepseek-v4-flash": (0.14, 0.28),
    "deepseek-r1": (0.55, 2.19),
    "deepseek-chat": (0.14, 0.28),
    "deepseek-v3": (0.28, 0.88),
    "deepseek-r1-0528": (0.55, 2.19),

    # 5. Kimi / Moonshot (via OpenRouter)
    "kimi-k2.7-code": (0.95, 4.00),
    "kimi-k2.6": (0.95, 4.00),
    "kimi-k2.5": (0.60, 3.00),
    "kimi-k2": (0.60, 3.00),
    "kimi": (0.95, 4.00),
    "moonshot": (0.95, 4.00),

    # 6. Meta Llama (via OpenRouter)
    "llama-3.3": (0.18, 0.60),
    "llama-3.1": (0.18, 0.60),
    "llama-4-maverick": (0.22, 0.88),
    "llama-4-scout": (0.18, 0.60),

    # 7. Qwen (via OpenRouter)
    "qwen3": (0.40, 1.60),
    "qwen2.5": (0.28, 0.88),
    "qwen-turbo": (0.14, 0.28),
    "qwq-32b": (0.15, 0.60),
    "qwen2-vl": (0.40, 1.20),
    # 8. Mistral (via OpenRouter)
    "mistral-large": (2.00, 6.00),
    "mistral-codestral": (0.30, 0.90),
    "mistral-nemo": (0.07, 0.07),
    "mistral-small-2603": (0.15, 0.60),
    # 9. Minimax (via OpenRouter)
    "minimax-01": (0.20, 0.20),
    # 10. Qwen3.7 Plus (via OpenRouter)
    "qwen3.7-plus": (0.32, 1.28),
    # 11. IBM Granite (via OpenRouter)
    "granite-4.1-8b": (0.00, 0.00),
}


# In-memory pricing cache: model_id -> (input_cost, output_cost, cache_read_input_cost)
_DB_PRICING_CACHE: dict[str, tuple[float, float, float]] = {}


def invalidate_pricing_cache() -> None:
    """Clear memory pricing cache so new DB updates take effect immediately."""
    _DB_PRICING_CACHE.clear()


def get_model_rates(model: str) -> tuple[float, float, float]:
    """Retrieve per-1M token rates (input, output, cache_read_input) from DB or PRICING_MAP."""
    model_lower = model.lower()
    if "/" in model_lower:
        model_lower = model_lower.split("/")[-1]

    if model_lower in _DB_PRICING_CACHE:
        return _DB_PRICING_CACHE[model_lower]

    # 1. Try querying DB table
    try:
        from app.core.database import get_db_conn
        with get_db_conn() as conn:
            cursor = conn.cursor()
            placeholder = "%s" if settings.DB_PROVIDER == "postgres" else "?"
            cursor.execute(
                f"SELECT input_cost_per_million, output_cost_per_million, cache_read_input_cost_per_million FROM model_pricing WHERE LOWER(model_id) = {placeholder};",
                (model_lower,)
            )
            row = cursor.fetchone()
            if row:
                if isinstance(row, (tuple, list)):
                    in_p = float(row[0])
                    out_p = float(row[1])
                    cache_p = float(row[2]) if row[2] is not None else round(in_p * 0.25, 4)
                else:
                    in_p = float(row["input_cost_per_million"])
                    out_p = float(row["output_cost_per_million"])
                    c_val = row.get("cache_read_input_cost_per_million")
                    cache_p = float(c_val) if c_val is not None else round(in_p * 0.25, 4)
                rates = (in_p, out_p, cache_p)
                _DB_PRICING_CACHE[model_lower] = rates
                return rates
    except Exception:
        pass

    # 2. Check exact match in static PRICING_MAP fallback
    if model_lower in PRICING_MAP:
        in_p, out_p = PRICING_MAP[model_lower]
        rates = (in_p, out_p, round(in_p * 0.25, 4))
        _DB_PRICING_CACHE[model_lower] = rates
        return rates

    # 3. Substring match
    sorted_pricing = sorted(PRICING_MAP.items(), key=lambda item: len(item[0]), reverse=True)
    for key, (in_p, out_p) in sorted_pricing:
        if key in model_lower:
            rates = (in_p, out_p, round(in_p * 0.25, 4))
            _DB_PRICING_CACHE[model_lower] = rates
            return rates

    fallback = (0.15, 0.60, 0.0375)
    _DB_PRICING_CACHE[model_lower] = fallback
    return fallback


def calculate_cost(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int = 0
) -> float:
    """Calculate the cost of an LLM invocation applying prompt caching discounts."""
    in_p, out_p, cache_p = get_model_rates(model)
    regular_input = max(0, input_tokens - cached_tokens)
    regular_cost = regular_input * (in_p / 1_000_000.0)
    cached_cost = cached_tokens * (cache_p / 1_000_000.0)
    output_cost = output_tokens * (out_p / 1_000_000.0)
    return round(regular_cost + cached_cost + output_cost, 6)


def log_usage_to_db(
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    context: dict[str, Any] | None,
    cached_tokens: int = 0,
    generation_id: str | None = None
) -> None:
    """Insert LLM invocation token counts and calculated cost into the local database."""
    from app.core.database import get_db_conn
    ctx = context or {}
    service = ctx.get("service", "unknown")
    campaign_id = ctx.get("campaign_id")
    thread_id = ctx.get("thread_id")
    user_id = ctx.get("user_id")
    workspace_id = ctx.get("workspace_id")
    key_level_used = ctx.get("key_level_used", "system")
    cost = calculate_cost(model, input_tokens, output_tokens, cached_tokens=cached_tokens)

    try:
        with get_db_conn() as conn:
            query = """
                INSERT INTO llm_usage_logs (
                    id, provider, model, service, campaign_id, thread_id, input_tokens, output_tokens, cached_tokens, calculated_cost, user_id, workspace_id, key_level_used, generation_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """
            if settings.DB_PROVIDER == "postgres":
                query = query.replace("?", "%s")
                
            conn.execute(
                query,
                (
                    str(uuid.uuid4()),
                    provider,
                    model,
                    service,
                    campaign_id,
                    thread_id,
                    input_tokens,
                    output_tokens,
                    cached_tokens,
                    cost,
                    user_id,
                    workspace_id,
                    key_level_used,
                    generation_id
                )
            )
            conn.commit()

        # If OpenRouter with generation_id and API key, trigger background reconciliation
        if generation_id and generation_id.startswith("gen-") and provider in ("openrouter", "deepseek", "kimi"):
            import asyncio
            from app.services.pricing_sync_service import reconcile_openrouter_cost
            api_key = ctx.get("api_key")
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(reconcile_openrouter_cost(generation_id, api_key))
            except RuntimeError:
                pass
    except Exception as e:
        logger.error("Failed to log LLM usage: %s", e)


# ---------------------------------------------------------------------------
# Provider routing table
# ---------------------------------------------------------------------------

# OpenRouter canonical model IDs for models that don't already carry a "/" prefix
_OPENROUTER_MODEL_MAP: dict[str, str] = {
    # OpenAI
    "gpt-4o-mini": "openai/gpt-4o-mini",
    "gpt-4o": "openai/gpt-4o",
    "gpt-4-turbo": "openai/gpt-4-turbo",
    "o1-preview": "openai/o1-preview",
    "o1-mini": "openai/o1-mini",
    "o1": "openai/o1",
    "o3-mini": "openai/o3-mini",
    "o4-mini": "openai/o4-mini",
    "o3": "openai/o3",
    "gpt-5.5-pro": "openai/gpt-5.5-pro",
    "gpt-5.5": "openai/gpt-5.5",
    "gpt-5.4": "openai/gpt-5.4",
    "gpt-5.4-mini": "openai/gpt-5.4-mini",
    "gpt-5.4-nano": "openai/gpt-5.4-nano",
    # Anthropic Claude
    "claude-opus-4.8": "anthropic/claude-opus-4.8",
    "claude-sonnet-5": "anthropic/claude-sonnet-5",
    "claude-sonnet-4.6": "anthropic/claude-sonnet-4.6",
    "claude-sonnet-4-5": "anthropic/claude-sonnet-4-5",
    "claude-haiku-4.5": "anthropic/claude-haiku-4.5",
    "claude-haiku-3-5": "anthropic/claude-3-5-haiku",
    "claude-3-5-sonnet": "anthropic/claude-3.5-sonnet",
    "claude-3-5-sonnet-latest": "anthropic/claude-3.5-sonnet",
    "claude-3-5-haiku": "anthropic/claude-3.5-haiku",
    "claude-3-5-haiku-latest": "anthropic/claude-3.5-haiku",
    "claude-3-opus": "anthropic/claude-3-opus",
    "claude-3-sonnet": "anthropic/claude-3-sonnet",
    "claude-3-haiku": "anthropic/claude-3-haiku",
    # DeepSeek
    "deepseek-chat": "deepseek/deepseek-chat",
    "deepseek-r1": "deepseek/deepseek-r1",
    "deepseek-r1-0528": "deepseek/deepseek-r1-0528",
    "deepseek-v3": "deepseek/deepseek-v3",
    "deepseek-v4-pro": "deepseek/deepseek-chat",
    "deepseek-v4-flash": "deepseek/deepseek-chat",
    # Kimi / Moonshot
    "kimi-k2.7-code": "moonshotai/kimi-k2.7-code",
    "kimi-k2.6": "moonshotai/kimi-k2.6",
    "kimi-k2.5": "moonshotai/kimi-k2.5",
    "kimi-k2": "moonshotai/kimi-k2",
    "kimi": "moonshotai/kimi-k2.5",
    "moonshot": "moonshotai/kimi-k2.5",
    # Meta Llama
    "llama-3.3-70b": "meta-llama/llama-3.3-70b-instruct",
    "llama-3.1-70b": "meta-llama/llama-3.1-70b-instruct",
    "llama-4-maverick": "meta-llama/llama-4-maverick",
    "llama-4-scout": "meta-llama/llama-4-scout",
    # Qwen
    "qwen3-235b": "qwen/qwen3-235b-a22b",
    "qwen3-30b": "qwen/qwen3-30b-a3b",
    "qwen2.5-72b": "qwen/qwen-2.5-72b-instruct",
    "qwq-32b": "qwen/qwq-32b",
    "qwen-turbo": "qwen/qwen-turbo",
    # Mistral
    "mistral-large": "mistralai/mistral-large",
    "mistral-codestral": "mistralai/codestral-2501",
    "mistral-nemo": "mistralai/mistral-nemo",
    "mistral": "mistralai/mistral-large",
    "mistral-small-2603": "mistralai/mistral-small-2603",
    # Minimax
    "minimax-01": "minimax/minimax-01",
    "minimax": "minimax/minimax-01",
    # Qwen
    "qwen3.7-plus": "qwen/qwen3.7-plus",
    # IBM Granite
    "granite-4.1-8b": "ibm-granite/granite-4.1-8b",
}


def _classify_model(model: str) -> str:
    """Return the provider name for any model name string."""
    m = model.lower().strip()
    # Gemini family
    if m.startswith("gemini-") or m.startswith("models/gemini-"):
        return "gemini"
    # Already a namespaced OpenRouter ID (e.g. "deepseek/deepseek-chat", "openai/gpt-5.4-nano")
    if "/" in m:
        return "openrouter"
    # Direct OpenAI models
    if m.startswith(("gpt-", "o1-", "o3-", "o4-", "chatgpt-")):
        return "openai"
    # Direct Anthropic Claude models
    if m.startswith("claude-"):
        return "anthropic"
    # Everything else → OpenRouter
    return "openrouter"


def _resolve_openrouter_model(model: str) -> str:
    """Map a friendly model name to the canonical OpenRouter model ID."""
    # Already namespaced — pass through
    if "/" in model:
        return model
    resolved = _OPENROUTER_MODEL_MAP.get(model.lower())
    if resolved:
        return resolved
    # Best-effort: return as-is (OpenRouter accepts many aliases)
    logger.warning("No explicit OpenRouter mapping for model=%r — passing through as-is", model)
    return model


class LLMService:
    """Thin facade around a single `LLMProvider`.

    Kept deliberately small: just forwards to the provider. The value is
    that callers depend on this shape instead of any vendor SDK.
    """

    def __init__(self, provider: LLMProvider) -> None:
        self._provider = provider

    @property
    def provider(self) -> LLMProvider:
        return self._provider

    @property
    def provider_name(self) -> str:
        return self._provider.name

    @property
    def model(self) -> str:
        return self._provider.model

    async def stream_chat(
        self,
        messages: Sequence[LLMMessage],
        *,
        tools: Sequence[LLMTool] = (),
        force_tool: str | None = None,
        log_context: dict[str, Any] | None = None,
    ) -> AsyncIterator[LLMChunk]:
        captured_usage = None
        async for chunk in self._provider.stream_chat(messages, tools=tools, force_tool=force_tool):
            if chunk.usage is not None:
                captured_usage = chunk.usage
            yield chunk

        if captured_usage:
            import asyncio
            await asyncio.to_thread(
                log_usage_to_db,
                provider=self.provider_name,
                model=self.model,
                input_tokens=captured_usage.input_tokens,
                output_tokens=captured_usage.output_tokens,
                cached_tokens=getattr(captured_usage, "cached_tokens", 0) or 0,
                generation_id=getattr(captured_usage, "generation_id", None),
                context=log_context,
            )

    async def parse_structured(
        self,
        messages: Sequence[LLMMessage],
        schema: type[BaseModel],
        log_context: dict[str, Any] | None = None,
    ) -> BaseModel:
        parsed_val, usage = await self._provider.parse_structured(messages, schema)
        if usage:
            if log_context and "usage_accumulator" in log_context:
                try:
                    log_context["usage_accumulator"].append(usage)
                except Exception:
                    pass
            import asyncio
            await asyncio.to_thread(
                log_usage_to_db,
                provider=self.provider_name,
                model=self.model,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cached_tokens=getattr(usage, "cached_tokens", 0) or 0,
                generation_id=getattr(usage, "generation_id", None),
                context=log_context,
            )
        return parsed_val


_llm_singleton: LLMService | None = None


def _default_model_for_provider(provider: str) -> str:
    return {
        "gemini": settings.GEMINI_MODEL or "gemini-3.1-flash-lite",
        "openai": settings.OPENAI_MODEL or "gpt-5.4-mini",
        "anthropic": settings.ANTHROPIC_MODEL or "claude-sonnet-4-5",
        "openrouter": settings.OPEN_ROUTER_MODEL_NAME or "openai/gpt-5.4-mini",
    }.get(provider, settings.OPEN_ROUTER_MODEL_NAME or "openai/gpt-5.4-mini")


def get_llm() -> LLMService:
    """Return an `LLMService` for the active user/workspace, or the server singleton."""
    credentials = _get_request_llm_credentials()
    if credentials:
        return _build_user_llm(credentials)

    user_id = get_current_user_id()
    workspace_id = get_active_workspace()
    if user_id or workspace_id:
        last_decrypt_error: str | None = None
        for candidate_provider in ("openai", "gemini", "anthropic", "openrouter"):
            try:
                resolved = resolve_llm_credentials(user_id, workspace_id, candidate_provider)
                model = resolved.model or _default_model_for_provider(candidate_provider)
                return _build_service_for_provider(candidate_provider, model, user_creds=None)
            except ValueError as exc:
                if "decrypt" in str(exc).lower():
                    last_decrypt_error = str(exc)
        if last_decrypt_error:
            raise ValueError(last_decrypt_error)

    _raise_if_server_fallback_disabled()

    global _llm_singleton
    if _llm_singleton is None:
        _llm_singleton = _build_llm()
    return _llm_singleton


def get_llm_for_model(model_name: str | None = None) -> LLMService:
    """Get an LLMService for a specific model name using provider-aware routing.

    Routing (hard rule, in order):
      1. model starts with "gemini-"              → Gemini
      2. model contains "/"                       → OpenRouter
      3. model starts with "gpt-" / "o1-" / etc. → OpenAI (falls back to OpenRouter)
      4. model starts with "claude-"              → Anthropic (falls back to OpenRouter)
      5. everything else                          → OpenRouter

    API keys resolve via personal BYOK (`user_llm_credentials`) or workspace BYOK
    (`workspace_llm_credentials`) according to the user's `llm_key_preference`.
    """
    if not model_name:
        return get_llm()

    normalized_model_name = model_name.strip()
    if "," in normalized_model_name:
        primary_model_name = normalized_model_name.split(",", 1)[0].strip()
        logger.info(
            "Received multi-model string %r for single-model LLM selection; using primary model %r",
            model_name,
            primary_model_name,
        )
        normalized_model_name = primary_model_name

    provider = _classify_model(normalized_model_name)

    # ── 1. Try per-user / workspace saved keys ──────────────────────────────
    user_creds = _get_request_llm_credentials()
    if not user_creds and not get_active_workspace():
        _raise_if_server_fallback_disabled()

    return _build_service_for_provider(provider, normalized_model_name, user_creds=user_creds)


def _openrouter_provider(
    *,
    api_key: str,
    model_name: str,
    tracer: Any,
    base_url: str | None = None,
) -> LLMProvider:
    openrouter_model = _resolve_openrouter_model(model_name)
    from app.llm.providers.openai_provider import OpenAIProvider
    return OpenAIProvider(
        api_key=api_key,
        model=openrouter_model,
        base_url=base_url or "https://openrouter.ai/api/v1",
        default_headers={
            "HTTP-Referer": "http://localhost:8000",
            "X-Title": "Law Delegation Research",
        },
        tracer=tracer,
        name="openrouter",
    )


def _build_service_for_provider(
    provider: str,
    model_name: str,
    *,
    user_creds: UserLLMCredentials | None,
) -> LLMService:
    """Build the correct LLMService given a classified provider and optional user/workspace keys."""
    tracer = get_tracer()

    if provider == "gemini":
        api_key, _base_url, err = _resolve_key_with_base_url("gemini", user_creds, settings.GEMINI_API_KEY)
        import os
        is_vertex = bool(os.environ.get("GOOGLE_APPLICATION_CREDENTIALS") and os.environ.get("GCP_PROJECT"))
        if not api_key and not is_vertex:
            raise ValueError(
                err
                or f"No Gemini API key found for model '{model_name}'. "
                "Add one in Settings → API Keys → Google Gemini."
            )
        from app.llm.providers.gemini_provider import GeminiProvider
        llm_provider: LLMProvider = GeminiProvider(api_key=api_key, model=model_name)
        return LLMService(llm_provider)

    if provider == "openai":
        api_key, base_url, err = _resolve_key_with_base_url("openai", user_creds, settings.OPENAI_API_KEY)
        if api_key:
            from app.llm.providers.openai_provider import OpenAIProvider
            llm_provider = OpenAIProvider(
                api_key=api_key,
                model=model_name,
                base_url=base_url or None,
                tracer=tracer,
                name="openai",
            )
            return LLMService(llm_provider)

        or_key, or_base_url, or_err = _resolve_key_with_base_url("openrouter", user_creds, settings.OPEN_ROUTER_API_KEY)
        if or_key:
            return LLMService(_openrouter_provider(api_key=or_key, model_name=model_name, tracer=tracer, base_url=or_base_url))

        raise ValueError(
            err
            or or_err
            or f"No OpenAI or OpenRouter API key found for model '{model_name}'. "
            "Add an OpenAI or OpenRouter API key in Settings → API Keys."
        )

    if provider == "anthropic":
        api_key, _base_url, err = _resolve_key_with_base_url("anthropic", user_creds, settings.ANTHROPIC_API_KEY)
        if api_key:
            from app.llm.providers.anthropic_provider import AnthropicProvider
            llm_provider = AnthropicProvider(
                api_key=api_key,
                model=model_name,
                name="anthropic",
            )
            return LLMService(llm_provider)

        or_key, or_base_url, or_err = _resolve_key_with_base_url("openrouter", user_creds, settings.OPEN_ROUTER_API_KEY)
        if or_key:
            return LLMService(_openrouter_provider(api_key=or_key, model_name=model_name, tracer=tracer, base_url=or_base_url))

        raise ValueError(
            err
            or or_err
            or f"No Anthropic or OpenRouter API key found for model '{model_name}'. "
            "Add an Anthropic or OpenRouter API key in Settings → API Keys."
        )

    # OpenRouter / other models
    api_key, base_url, err = _resolve_key_with_base_url("openrouter", user_creds, settings.OPEN_ROUTER_API_KEY)
    if not api_key:
        raise ValueError(
            err
            or f"No OpenRouter API key found for model '{model_name}'. "
            "Add one in Settings → API Keys → OpenRouter."
        )
    return LLMService(_openrouter_provider(api_key=api_key, model_name=model_name, tracer=tracer, base_url=base_url))


def _resolve_key_with_base_url(
    provider: str,
    user_creds: UserLLMCredentials | None,
    server_env_key: str | None,
) -> tuple[str | None, str | None, str | None]:
    """Resolve (api_key, base_url, error_reason) across personal + workspace BYOK stores."""
    user_id = get_current_user_id()
    workspace_id = get_active_workspace()
    decrypt_error: str | None = None

    if user_id or workspace_id:
        try:
            resolved = resolve_llm_credentials(user_id, workspace_id, provider)
            if resolved.api_key:
                return resolved.api_key, resolved.base_url, None
        except ValueError as exc:
            msg = str(exc)
            low = msg.lower()
            if "decrypt" in low or "workspace keys only" in low or "database error" in low:
                decrypt_error = msg
        except Exception as exc:
            logger.warning("Unexpected error resolving %s credentials: %s", provider, exc)

    if user_creds and user_creds.provider.lower() == provider and user_creds.api_key:
        return user_creds.api_key, user_creds.base_url, None

    # Pure BYOK security: Never fall back to server host .env keys unless explicitly enabled
    if getattr(settings, "ALLOW_SERVER_LLM_FALLBACK", False):
        return (server_env_key or None), None, decrypt_error
    return None, None, decrypt_error


def _pick_key(
    provider: str,
    user_creds: UserLLMCredentials | None,
    server_env_key: str | None,
) -> str | None:
    """Return the best API key for `provider`."""
    api_key, _base_url, _err = _resolve_key_with_base_url(provider, user_creds, server_env_key)
    return api_key


def reset_llm() -> None:
    """Clear the singleton. Intended for tests that swap providers."""
    global _llm_singleton
    _llm_singleton = None


def _get_request_llm_credentials() -> UserLLMCredentials | None:
    user_id = get_current_user_id()
    if not user_id:
        return None
    try:
        return get_user_llm_credentials(user_id)
    except Exception as exc:
        logger.warning("Failed to load active user LLM credentials for user %s: %s", user_id, exc)
        return None


def _raise_if_server_fallback_disabled() -> None:
    user_id = get_current_user_id()
    if user_id and not settings.ALLOW_SERVER_LLM_FALLBACK:
        raise ValueError("No LLM API key is configured for this user. Add one in Settings.")


def _build_user_llm(
    credentials: UserLLMCredentials,
    *,
    model_name: str | None = None,
) -> LLMService:
    """Build an LLM service using the current user's *active* saved provider credentials."""
    tracer = get_tracer()
    provider_name = credentials.provider.lower()
    model = model_name or credentials.model

    if provider_name == "gemini":
        from app.llm.providers.gemini_provider import GeminiProvider
        provider: LLMProvider = GeminiProvider(
            api_key=credentials.api_key,
            model=model,
        )
        return LLMService(provider)

    if provider_name == "openai":
        from app.llm.providers.openai_provider import OpenAIProvider
        provider = OpenAIProvider(
            api_key=credentials.api_key,
            model=model,
            base_url=credentials.base_url or None,
            tracer=tracer,
            name="openai",
        )
        return LLMService(provider)

    if provider_name == "anthropic":
        from app.llm.providers.anthropic_provider import AnthropicProvider
        provider = AnthropicProvider(
            api_key=credentials.api_key,
            model=model,
            name="anthropic",
        )
        return LLMService(provider)

    return LLMService(
        _openrouter_provider(
            api_key=credentials.api_key,
            model_name=model,
            tracer=tracer,
            base_url=credentials.base_url,
        )
    )


def _build_llm() -> LLMService:
    """Pick a provider based on settings and wrap it in an `LLMService`."""
    tracer = get_tracer()
    provider_name = (settings.LLM_PROVIDER or "auto").lower()

    if provider_name == "gemini" or (provider_name == "auto" and settings.GEMINI_API_KEY):
        from app.llm.providers.gemini_provider import GeminiProvider
        provider = GeminiProvider(
            api_key=settings.GEMINI_API_KEY,
            model=settings.GEMINI_MODEL,
        )
        logger.info("LLMService initialized: gemini (model=%s)", provider.model)
    else:
        # Route all other providers via OpenRouter
        api_key = settings.OPEN_ROUTER_API_KEY
        if not api_key:
            # Fall back to other keys for backward compatibility
            if provider_name == "openai":
                api_key = settings.OPENAI_API_KEY
            elif provider_name == "anthropic":
                api_key = settings.ANTHROPIC_API_KEY
        
        if not api_key:
            raise ValueError(
                "No OpenRouter API key found. "
                "All non-Gemini models route via OpenRouter. "
                "Please configure OPEN_ROUTER_API_KEY in your .env file."
            )
        
        raw_model = settings.OPEN_ROUTER_MODEL_NAME
        if provider_name == "openai" and settings.OPENAI_MODEL:
            raw_model = settings.OPENAI_MODEL
        elif provider_name == "anthropic" and settings.ANTHROPIC_MODEL:
            raw_model = settings.ANTHROPIC_MODEL
            
        model = _resolve_openrouter_model(raw_model)
        
        from app.llm.providers.openai_provider import OpenAIProvider
        provider = OpenAIProvider(
            api_key=api_key,
            model=model,
            base_url="https://openrouter.ai/api/v1",
            default_headers={
                "HTTP-Referer": "http://localhost:8000",
                "X-Title": "Law Delegation Research",
            },
            tracer=tracer,
            name="openrouter",
        )
        logger.info("LLMService initialized: openrouter (model=%s)", provider.model)

    return LLMService(provider)
