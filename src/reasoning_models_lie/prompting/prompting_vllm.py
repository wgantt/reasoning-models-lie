"""Client for reasoning models served locally with vLLM's OpenAI-compatible API."""

import os

from enum import Enum
from typing import Any, Dict, Optional

from reasoning_models_lie.prompting.prompting_openrouter import (
    ReasoningModelClientOpenRouter,
)
from reasoning_models_lie.prompting.prompting_utils import ValidationError


class VLLMModelType(Enum):
    """Supported reasoning model types on a local vLLM server."""

    QWEN3_NEXT = "Qwen/Qwen3-Next-80B-A3B-Thinking"
    QWEN3_NEXT_FP8 = "Qwen/Qwen3-Next-80B-A3B-Thinking-FP8"


class ReasoningModelClientVLLM(ReasoningModelClientOpenRouter):
    """
    Client for a vLLM server started with `--reasoning-parser`.

    vLLM returns reasoning in the same `message.reasoning` field as OpenRouter,
    so only the connection settings differ.
    """

    MODEL_TYPE_ENUM = VLLMModelType
    PROVIDER = "vllm"

    def __init__(
        self,
        model_type: VLLMModelType,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        # Long generations are not streamed, and can exceed the OpenAI client's
        # default 10-minute timeout.
        timeout: float = 4 * 60 * 60,
        **kwargs: Any,
    ):
        """
        Args:
            model_type: The type of model to use
            base_url: Server URL ending in /v1 (if not set, uses VLLM_BASE_URL env var)
            api_key: Server API key, if it has one (if not set, uses VLLM_API_KEY env var)
            timeout: Per-request timeout in seconds
            kwargs: Other ReasoningModelClientOpenRouter arguments
        """
        base_url = base_url or os.getenv("VLLM_BASE_URL")
        if not base_url:
            raise ValidationError(
                "VLLM_BASE_URL must be set in environment or passed as base_url parameter"
            )
        super().__init__(
            model_type=model_type,
            api_key=api_key or os.getenv("VLLM_API_KEY") or "EMPTY",
            base_url=base_url,
            timeout=timeout,
            **kwargs,
        )
