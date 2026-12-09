"""AI provider abstractions and Phase 3.2 visual intelligence modules."""

from backend.ai.code_synthesis_provider import GeminiCodeSynthesisProvider, SynthesisProvider
from backend.ai.gemini_provider import GeminiProvider, prepare_sanitized_png
from backend.ai.mock_provider import MockAIProvider
from backend.ai.mock_synthesis_provider import build_mock_synthesis_payload
from backend.ai.model_registry import (
    GeminiModelSpec,
    inspect_model_compatibility,
    list_supported_models,
    normalize_model_id,
)
from backend.ai.provider import (
    AIProvider,
    AIProviderError,
    ProviderConfigurationError,
    ProviderInputLimitError,
    ProviderModelUnavailableError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    ProviderUsageTelemetry,
    RetryPolicy,
)
from backend.ai.runtime_config import AIRuntimeManager
from backend.ai.reconciliation import deduplicate_recommendations, reconcile_visual_intelligence
from backend.ai.recommendation_engine import build_deterministic_recommendations
from backend.ai.visual_intelligence import VisualIntelligenceEngine

__all__ = [
    "AIProvider",
    "AIProviderError",
    "AIRuntimeManager",
    "GeminiCodeSynthesisProvider",
    "GeminiModelSpec",
    "GeminiProvider",
    "MockAIProvider",
    "ProviderConfigurationError",
    "ProviderInputLimitError",
    "ProviderModelUnavailableError",
    "ProviderRateLimitError",
    "ProviderResponseError",
    "ProviderTimeoutError",
    "ProviderUnavailableError",
    "ProviderUsageTelemetry",
    "RetryPolicy",
    "SynthesisProvider",
    "VisualIntelligenceEngine",
    "build_deterministic_recommendations",
    "build_mock_synthesis_payload",
    "deduplicate_recommendations",
    "inspect_model_compatibility",
    "list_supported_models",
    "normalize_model_id",
    "prepare_sanitized_png",
    "reconcile_visual_intelligence",
]
