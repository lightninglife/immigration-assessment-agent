"""Sprint 16D: secure AI provider configuration tests."""

import pytest
from pydantic import ValidationError

from app.ai_config import AIConfig, load_ai_config


def test_default_provider_is_local(monkeypatch):
    monkeypatch.delenv("IMMIGRATION_AI_PROVIDER", raising=False)

    config = load_ai_config()

    assert config.provider == "local_safe"
    assert config.external_inference_enabled is False


def test_explicit_local_provider(monkeypatch):
    monkeypatch.setenv("IMMIGRATION_AI_PROVIDER", "local_safe")

    assert load_ai_config().provider == "local_safe"


@pytest.mark.parametrize(
    "provider",
    ["external", "openai", "anthropic", "unknown", ""],
)
def test_unsupported_provider_rejected(monkeypatch, provider):
    monkeypatch.setenv("IMMIGRATION_AI_PROVIDER", provider)

    with pytest.raises(ValidationError):
        load_ai_config()


def test_external_inference_cannot_be_enabled():
    with pytest.raises(ValidationError):
        AIConfig(
            provider="local_safe",
            external_inference_enabled=True,
        )


def test_configuration_is_immutable():
    config = AIConfig()

    with pytest.raises(ValidationError):
        config.provider = "external"
