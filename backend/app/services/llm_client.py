"""Shared HTTP client for Groq chat completion and audio transcription requests."""

import re
import time
from typing import Any, Dict, Optional
import httpx

from backend.app.core.config import settings


def _compute_429_wait(resp: Any, attempt: int) -> float:
    wait_sec = 4.0 + (attempt * 2.0)
    try:
        err_data = resp.json()
        err_msg = err_data.get("error", {}).get("message", "")
        match = re.search(r"try again in ([0-9.]+)s", err_msg)
        if match:
            wait_sec = float(match.group(1)) + 0.5
    except Exception:
        pass
    return wait_sec


def _post_with_retry(
    url: str,
    *,
    timeout: Optional[float] = None,
    max_attempts: Optional[int] = None,
    error_prefix: str = "Groq API request failed",
    **post_kwargs: Any,
) -> Any:
    if not settings.GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY is not configured on the server.")

    eff_timeout = float(timeout if timeout is not None else settings.LLM_TIMEOUT_SECONDS)
    eff_attempts = max(1, int(max_attempts if max_attempts is not None else settings.LLM_MAX_ATTEMPTS))
    headers = {"Authorization": f"Bearer {settings.GROQ_API_KEY}"}

    resp = None
    try:
        for attempt in range(eff_attempts):
            with httpx.Client(timeout=eff_timeout) as client:
                resp = client.post(
                    url,
                    headers=headers,
                    **post_kwargs,
                )
            if resp.status_code == 429 and attempt < (eff_attempts - 1):
                time.sleep(_compute_429_wait(resp, attempt))
                continue
            break
    except httpx.RequestError as re_err:
        raise RuntimeError(f"Network error communicating with Groq API: {str(re_err)}") from re_err

    if resp is None or resp.status_code != 200:
        status_code = resp.status_code if resp is not None else "unknown"
        text = resp.text if resp is not None else "no response"
        raise RuntimeError(f"{error_prefix} with status {status_code}: {text}")

    return resp


def chat_completion(
    payload: Dict[str, Any],
    *,
    timeout: Optional[float] = None,
    max_attempts: Optional[int] = None,
    url: Optional[str] = None,
    error_prefix: str = "Groq chat completion request failed",
) -> Any:
    """Send a chat completion request to Groq with 429 retry and error handling."""
    target_url = url or f"{settings.GROQ_BASE_URL.rstrip('/')}/chat/completions"
    return _post_with_retry(
        target_url,
        timeout=timeout,
        max_attempts=max_attempts,
        error_prefix=error_prefix,
        json=payload,
    )


def audio_transcription(
    files: Dict[str, Any],
    data: Dict[str, Any],
    *,
    timeout: float = 25.0,
    max_attempts: Optional[int] = None,
    url: Optional[str] = None,
    error_prefix: str = "Groq Whisper transcription failed",
) -> Any:
    """Send an audio transcription request to Groq Whisper with 429 retry and error handling."""
    target_url = url or f"{settings.GROQ_BASE_URL.rstrip('/')}/audio/transcriptions"
    return _post_with_retry(
        target_url,
        timeout=timeout,
        max_attempts=max_attempts,
        error_prefix=error_prefix,
        files=files,
        data=data,
    )
