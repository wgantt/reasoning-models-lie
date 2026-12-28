"""Utilities and exceptions for prompting language models.

This module provides common utilities, custom exceptions, and constants
used across different prompting implementations.
"""

import asyncio
import time

from enum import Enum
from typing import Any, Awaitable, Optional, Tuple


class PromptingError(Exception):
    """Base exception for prompting errors."""

    pass


class APIError(PromptingError):
    """Exception raised for API-related errors."""

    pass


class ResponseParsingError(PromptingError):
    """Exception raised when response parsing fails."""

    pass


class ValidationError(PromptingError):
    """Exception raised for input validation errors."""

    pass


class ClientType(Enum):
    LANGCHAIN = "langchain"
    TOGETHER = "together"
    OPENROUTER = "openrouter"
    VLLM = "vllm"


async def timed_request(
    request: Awaitable[Any], time_limit: Optional[float] = None
) -> Tuple[Any, float]:
    """Await a request and return its response and how many seconds it took.

    Args:
        request: The request to await.
        time_limit: Seconds after which to give up, including the API client's own
            retries. The API clients' timeouts don't limit the total time: they only
            apply while the server sends nothing. None for no limit.

    Raises:
        TimeoutError: If the request takes longer than time_limit.
    """
    start = time.monotonic()
    try:
        response = await asyncio.wait_for(request, time_limit)
    except asyncio.TimeoutError as e:
        seconds = time.monotonic() - start
        if time_limit is None or seconds < time_limit:
            raise  # not from the time limit
        raise TimeoutError(f"Request exceeded the {time_limit:g}s time limit") from e
    return response, round(time.monotonic() - start, 1)


THINKING_TAG_REGEX = r"(.*?)</think>"
RESPONSE_REGEX = r"</think>(.*)"
