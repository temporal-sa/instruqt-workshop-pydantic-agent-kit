"""VendorGate shared workshop foundation: Mock ERP service and LLM model factory."""

from vendorgate.erp_service import DEFAULT_DELAY_SECONDS, DEFAULT_HOST, DEFAULT_PORT, create_app
from vendorgate.model_factory import (
    DEFAULT_MODEL,
    ModelConfig,
    ModelConfigurationError,
    build_model,
    resolve_model_config,
)

__all__ = [
    "DEFAULT_DELAY_SECONDS",
    "DEFAULT_HOST",
    "DEFAULT_MODEL",
    "DEFAULT_PORT",
    "ModelConfig",
    "ModelConfigurationError",
    "build_model",
    "create_app",
    "resolve_model_config",
]
