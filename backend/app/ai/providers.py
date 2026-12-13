"""AI provider configuration inspection (without making paid calls or exposing secrets)."""

from backend.app.core.config.settings import Settings, is_configured_value
from backend.app.schemas.health import AIProviderStatus


def get_ai_providers_status(settings: Settings) -> list[AIProviderStatus]:
    """Return configuration status for LLM, reranker, and embedding providers."""
    openrouter_ok = is_configured_value(settings.openrouter_api_key)
    openai_ok = is_configured_value(settings.openai_api_key)
    cohere_ok = is_configured_value(settings.cohere_api_key)

    return [
        AIProviderStatus(
            provider="openrouter",
            configured=openrouter_ok,
            role="Primary LLM & Autonomous Agent Responses",
            model=settings.openrouter_default_model,
            detail=(
                "OPENROUTER_API_KEY configured."
                if openrouter_ok
                else "OPENROUTER_API_KEY is not configured."
            ),
        ),
        AIProviderStatus(
            provider="cohere",
            configured=cohere_ok,
            role="Relevance Reranking",
            model=settings.reranker_model,
            detail=(
                "COHERE_API_KEY configured."
                if cohere_ok
                else "COHERE_API_KEY is not configured (optional if using OpenRouter/cross-encoder)."
            ),
        ),
        AIProviderStatus(
            provider="openai",
            configured=openai_ok,
            role="Secondary LLM Provider",
            model=settings.openai_default_model,
            detail=(
                "OPENAI_API_KEY configured."
                if openai_ok
                else "OPENAI_API_KEY is not configured (optional when OpenRouter is primary)."
            ),
        ),
        AIProviderStatus(
            provider="sentence-transformers",
            configured=bool(settings.embedding_model_name),
            role=f"Semantic Embeddings ({settings.embedding_dimension}d)",
            model=settings.embedding_model_name,
            detail=f"Configured for device='{settings.embedding_device}' (local model weights download on first use).",
        ),
    ]
