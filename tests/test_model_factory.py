"""Behavioral tests for the shared VendorGate LLM Model Factory."""

from __future__ import annotations

import pytest
from pydantic_ai.models.google import GoogleModel
from pydantic_ai.models.openai import OpenAIChatModel

from vendorgate.model_factory import (
    DEFAULT_MODEL,
    ModelConfigurationError,
    build_model,
    resolve_model_config,
)


def test_openai_compatible_path_with_model_precedence():
    # Uses OPENAI_MODEL when LLM_MODEL is absent
    env = {
        "OPENAI_BASE_URL": "http://127.0.0.1:9999/v1",
        "OPENAI_API_KEY": "sk-test-key",
        "OPENAI_MODEL": "gemini-4-hydrogen",
    }
    config = resolve_model_config(env)
    assert config.provider == "openai_compatible"
    assert config.model_name == "gemini-4-hydrogen"
    assert config.base_url == "http://127.0.0.1:9999/v1"
    assert config.api_key == "sk-test-key"

    model = build_model(env)
    assert isinstance(model, OpenAIChatModel)
    assert model.model_name == "gemini-4-hydrogen"

    # LLM_MODEL overrides OPENAI_MODEL, and OpenAI path takes precedence over GEMINI_API_KEY
    env_override = {
        **env,
        "LLM_MODEL": "gemini-2.5-pro",
        "GEMINI_API_KEY": "unused-gemini-key",
    }
    override_model = build_model(env_override)
    assert isinstance(override_model, OpenAIChatModel)
    assert override_model.model_name == "gemini-2.5-pro"

    # Falls back to DEFAULT_MODEL when neither LLM_MODEL nor OPENAI_MODEL is set
    env_default = {
        "OPENAI_BASE_URL": "http://127.0.0.1:9999/v1",
        "OPENAI_API_KEY": "sk-test-key",
    }
    default_model = build_model(env_default)
    assert isinstance(default_model, OpenAIChatModel)
    assert default_model.model_name == DEFAULT_MODEL


def test_direct_gemini_fallback_when_gemini_api_key_set():
    env = {
        "GEMINI_API_KEY": "fake-gemini-key",
    }
    config = resolve_model_config(env)
    assert config.provider == "google_gemini"
    assert config.model_name == DEFAULT_MODEL
    assert config.api_key == "fake-gemini-key"
    assert config.base_url is None

    model = build_model(env)
    assert isinstance(model, GoogleModel)
    assert model.model_name == DEFAULT_MODEL

    env_custom = {
        "GEMINI_API_KEY": "fake-gemini-key",
        "LLM_MODEL": "gemini-2.5-pro",
    }
    custom_model = build_model(env_custom)
    assert isinstance(custom_model, GoogleModel)
    assert custom_model.model_name == "gemini-2.5-pro"


def test_missing_or_partial_credentials_raise_actionable_error():
    with pytest.raises(ModelConfigurationError) as exc_info:
        build_model({})
    msg = str(exc_info.value)
    assert "OPENAI_BASE_URL" in msg
    assert "OPENAI_API_KEY" in msg
    assert "GEMINI_API_KEY" in msg

    # Partial OpenAI config without GEMINI_API_KEY also fails loudly
    with pytest.raises(ModelConfigurationError) as partial_exc:
        build_model({"OPENAI_BASE_URL": "http://127.0.0.1:9999/v1"})
    assert "OPENAI_API_KEY" in str(partial_exc.value)
