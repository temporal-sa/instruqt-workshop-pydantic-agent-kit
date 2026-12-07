"""Shared LLM Model Factory for VendorGate workshop exercises.

Resolution order:
1. When OPENAI_BASE_URL and OPENAI_API_KEY are set (Instruqt LiteLLM secret
   broker OR automated deterministic test seam), use OpenAIChatModel + OpenAIProvider.
2. Otherwise, when GEMINI_API_KEY is set (local laptop direct Gemini path),
   use native GoogleModel + GoogleProvider.
3. Otherwise, fail loudly with an actionable configuration error.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import os
from typing import Literal

from pydantic_ai.models import Model
from pydantic_ai.models.google import GoogleModel
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.google import GoogleProvider
from pydantic_ai.providers.openai import OpenAIProvider

DEFAULT_MODEL = "gemini-4-hydrogen"

ProviderKind = Literal["openai_compatible", "google_gemini"]


class ModelConfigurationError(ValueError):
    """Raised when no valid LLM provider credentials are configured."""


@dataclass(frozen=True)
class ModelConfig:
    """Resolved LLM provider configuration."""

    provider: ProviderKind
    model_name: str
    api_key: str
    base_url: str | None = None


def _clean(env: Mapping[str, str], key: str) -> str:
    return env.get(key, "").strip()


def resolve_model_config(env: Mapping[str, str] | None = None) -> ModelConfig:
    """Resolve LLM provider and model configuration from environment variables."""
    source = os.environ if env is None else env

    openai_base_url = _clean(source, "OPENAI_BASE_URL")
    openai_api_key = _clean(source, "OPENAI_API_KEY")
    gemini_api_key = _clean(source, "GEMINI_API_KEY")

    if openai_base_url and openai_api_key:
        model_name = (
            _clean(source, "LLM_MODEL")
            or _clean(source, "OPENAI_MODEL")
            or DEFAULT_MODEL
        )
        return ModelConfig(
            provider="openai_compatible",
            model_name=model_name,
            api_key=openai_api_key,
            base_url=openai_base_url,
        )

    if gemini_api_key:
        model_name = _clean(source, "LLM_MODEL") or DEFAULT_MODEL
        return ModelConfig(
            provider="google_gemini",
            model_name=model_name,
            api_key=gemini_api_key,
            base_url=None,
        )

    details: list[str] = []
    if openai_base_url and not openai_api_key:
        details.append("OPENAI_BASE_URL is set, but OPENAI_API_KEY is missing.")
    elif openai_api_key and not openai_base_url:
        details.append("OPENAI_API_KEY is set, but OPENAI_BASE_URL is missing.")

    prefix = f"{' '.join(details)} " if details else ""
    raise ModelConfigurationError(
        f"{prefix}No LLM credentials configured. Configure one of:\n"
        "  1) LiteLLM / OpenAI-compatible gateway (Instruqt default): "
        "export OPENAI_BASE_URL=... and OPENAI_API_KEY=... (optional: LLM_MODEL / OPENAI_MODEL)\n"
        "  2) Direct Google Gemini (local laptop): "
        "export GEMINI_API_KEY=... (optional: LLM_MODEL)"
    )


def build_model(env: Mapping[str, str] | None = None) -> Model:
    """Construct a Pydantic AI Model instance from environment configuration."""
    config = resolve_model_config(env)
    if config.provider == "openai_compatible":
        return OpenAIChatModel(
            config.model_name,
            provider=OpenAIProvider(
                base_url=config.base_url,
                api_key=config.api_key,
            ),
        )
    return GoogleModel(
        config.model_name,
        provider=GoogleProvider(api_key=config.api_key),
    )
