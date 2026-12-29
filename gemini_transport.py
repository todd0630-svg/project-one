import json
import random
import time
from typing import Any, Optional

try:
    from google import genai
    from google.genai import types
except ImportError as exc:
    raise ImportError(
        "google-genai is required for gemini_transport. "
        "Install it with `python -m pip install google-genai`."
    ) from exc

from signal_noise.league import (
    TokenBreakdown,
    TransportResult,
    normalized_transport,
)


def extract_usage_tokens(response: Any) -> Optional[int]:
    usage = getattr(response, "usage_metadata", None)
    if usage is None:
        return None
    total = getattr(usage, "total_token_count", None)
    if total is not None:
        return int(total)
    parts = [
        getattr(usage, "prompt_token_count", None),
        getattr(usage, "candidates_token_count", None),
        getattr(usage, "thoughts_token_count", None),
    ]
    present = [int(part) for part in parts if part is not None]
    return sum(present) if present else None


def extract_token_breakdown(response: Any) -> TokenBreakdown:
    usage = getattr(response, "usage_metadata", None)
    if usage is None:
        return TokenBreakdown()

    def _int_or_none(attr: str) -> Optional[int]:
        value = getattr(usage, attr, None)
        return int(value) if value is not None else None

    return TokenBreakdown(
        prompt_token_count=_int_or_none("prompt_token_count"),
        candidates_token_count=_int_or_none("candidates_token_count"),
        thoughts_token_count=_int_or_none("thoughts_token_count"),
        total_token_count=_int_or_none("total_token_count"),
    )


def _is_timeout_exception(exc: BaseException) -> bool:
    if isinstance(exc, TimeoutError):
        return True
    name = type(exc).__name__.lower()
    message = str(exc).lower()
    return "timeout" in name or "deadline" in message or "timed out" in message


def _is_rate_limit_exception(exc: BaseException) -> bool:
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if code == 429:
        return True
    message = str(exc).lower()
    return (
        "429" in message
        or "resource_exhausted" in message
        or "rate limit" in message
        or "quota" in message
    )


def make_gemini_transport(
    client: Optional[genai.Client] = None,
    default_model: str = "gemini-2.5-flash",
    temperature: float = 0.2,
    timeout_seconds: Optional[float] = None,
    model_aliases: Optional[dict[str, str]] = None,
    max_retries: int = 5,
    base_backoff_s: float = 1.0,
    max_backoff_s: float = 30.0,
):
    genai_client = client or genai.Client()

    @normalized_transport
    def _transport(
        model_id: str,
        system_prompt: str,
        user_json: str,
        token_budget: int,
    ) -> TransportResult:
        aliases = model_aliases or {
            "model-a": default_model,
            "model-b": default_model,
            "model-c": default_model,
            "model-d": default_model,
        }
        target_model = aliases.get(model_id, model_id or default_model)
        http_options = (
            types.HttpOptions(timeout=timeout_seconds)
            if timeout_seconds is not None
            else None
        )
        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=temperature,
            max_output_tokens=token_budget,
            response_mime_type="application/json",
            http_options=http_options,
        )
        retries = 0
        while True:
            try:
                response = genai_client.models.generate_content(
                    model=target_model,
                    contents=user_json,
                    config=config,
                )
                break
            except Exception as exc:
                if _is_rate_limit_exception(exc) and retries < max_retries:
                    retries += 1
                    exponential = min(
                        max_backoff_s,
                        base_backoff_s * (2 ** (retries - 1)),
                    )
                    time.sleep(random.uniform(0.0, exponential))
                    continue
                if _is_timeout_exception(exc):
                    return TransportResult(
                        text=json.dumps({
                            "diplomacy": [],
                            "claims": [],
                            "orders": {},
                        }),
                        used_tokens=None,
                        timed_out=True,
                        token_breakdown=TokenBreakdown(),
                        retries_used=retries,
                    )
                raise

        text = getattr(response, "text", None) or "{}"
        breakdown = extract_token_breakdown(response)
        return TransportResult(
            text=text,
            used_tokens=breakdown.resolved_total(),
            timed_out=False,
            token_breakdown=breakdown,
            retries_used=retries,
        )

    return _transport
