"""Sprint 16D: controlled AI provider factory tests."""

import pytest
from pydantic import ValidationError

from app.ai_config import AIConfig
from app.ai_factory import get_ai_provider
from app.ai_safe_provider import LocalSafeProvider


def test_factory_defaults_to_local_provider(monkeypatch):
    monkeypatch.delenv("IMMIGRATION_AI_PROVIDER", raising=False)

    provider = get_ai_provider()

    assert isinstance(provider, LocalSafeProvider)


def test_factory_accepts_explicit_local_config():
    provider = get_ai_provider(AIConfig(provider="local_safe"))

    assert isinstance(provider, LocalSafeProvider)


def test_factory_rejects_unsupported_environment(monkeypatch):
    monkeypatch.setenv("IMMIGRATION_AI_PROVIDER", "external")

    with pytest.raises(ValidationError):
        get_ai_provider()


def test_factory_rejects_invalid_provider_config():
    with pytest.raises(ValidationError):
        AIConfig(provider="external")


def test_factory_rejects_external_inference():
    with pytest.raises(ValidationError):
        AIConfig(
            provider="local_safe",
            external_inference_enabled=True,
        )
