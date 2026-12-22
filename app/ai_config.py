"""AI provider configuration with a local-only security default."""

import os
from typing import Literal

from pydantic import BaseModel, ConfigDict


class AIConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: Literal["local_safe", "local_ollama"] = "local_safe"
    external_inference_enabled: Literal[False] = False


def load_ai_config() -> AIConfig:
    """Reject unsupported providers; never enable external inference."""

    provider = os.environ.get(
        "IMMIGRATION_AI_PROVIDER", "local_safe"
    )

    return AIConfig(
        provider=provider,
        external_inference_enabled=False,
    )
