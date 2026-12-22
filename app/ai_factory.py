"""Centralized, fail-closed AI provider selection."""

from .ai_config import AIConfig, load_ai_config
from .ai_safe_provider import LocalSafeProvider, SafeExplanationProvider


def get_ai_provider(
    config: AIConfig | None = None,
) -> SafeExplanationProvider:
    """Return only explicitly supported privacy-bounded providers."""

    if config is None:
        config = load_ai_config()

    if config.external_inference_enabled:
        raise RuntimeError("External AI inference is disabled")

    if config.provider == "local_safe":
        return LocalSafeProvider()

    if config.provider == "local_ollama":
        from .ai_ollama_provider import LocalOllamaProvider
        return LocalOllamaProvider()

    raise RuntimeError("Unsupported AI provider")
