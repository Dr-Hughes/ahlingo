# -*- coding: utf-8 -*-
"""
OpenAI-compatible client for schema-constrained structured generation.

This is the single place that talks to the LLM. Everything else hands it a
Pydantic model and a prompt and gets back a validated instance (or None).

Structured output strategies (``structured_output`` setting):

* ``"json_schema"`` (default) -- ``response_format={"type": "json_schema", ...}``.
  Servers with grammar-constrained decoding (llama.cpp, vLLM, LM Studio, MLX
  servers, ...) then *guarantee* schema-shaped JSON in ``message.content``. It
  works with reasoning ("thinking") on: the reasoning arrives separately in
  ``reasoning_content`` and the content is still the constrained JSON.
* ``"tools"`` -- a single forced tool call whose parameters are the schema.
  Some servers silently ignore a *forced* ``tool_choice`` and answer in prose,
  so the response is parsed from the tool call if present, else salvaged from
  the content.

If the server rejects ``response_format`` outright (HTTP 4xx), the client falls
back to ``"tools"`` once and remembers that for the rest of the run.

Every response is validated against the Pydantic model; on failure the
validation error is fed back to the model as a repair turn (``max_retries``).

Thinking is toggled per call via ``extra_body={"chat_template_kwargs":
{"enable_thinking": bool}}`` (Qwen3/Qwen4-style chat templates), and the
sampling profile follows the thinking mode (see ``THINKING_SAMPLING`` /
``NON_THINKING_SAMPLING``).

Model selection is explicit: there is no "auto" (picking ``models.data[0]``
would pick whatever the server happens to list first, e.g. a TTS model) and no
silent fallback model. ``LLMClient.verify_model()`` errors clearly if the
configured model is not served.
"""

import json
import logging
import os
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Type, TypeVar

import openai
from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)

_TOOL_NAME = "submit_result"

# Recommended sampling for Qwen-style hybrid reasoning models.
THINKING_SAMPLING: Dict[str, float] = {
    "temperature": 1.0,
    "top_p": 0.95,
    "top_k": 20,
    "presence_penalty": 0.0,
}
NON_THINKING_SAMPLING: Dict[str, float] = {
    "temperature": 0.7,
    "top_p": 0.8,
    "top_k": 20,
    "presence_penalty": 1.5,
}

ENV_PREFIXES = {
    "generation": "AHLINGO_LLM_",
    "validation": "AHLINGO_VALIDATION_LLM_",
}


class LLMConfigError(RuntimeError):
    """Raised when the LLM endpoint/model configuration is unusable."""


def _strip_keys(obj: Any, keys: Sequence[str]) -> Any:
    """Copy of a JSON schema without the given keywords (at any depth)."""
    if isinstance(obj, dict):
        return {k: _strip_keys(v, keys) for k, v in obj.items() if k not in keys}
    if isinstance(obj, list):
        return [_strip_keys(v, keys) for v in obj]
    return obj


@dataclass
class LLMSettings:
    """Connection + request settings for one OpenAI-compatible endpoint."""

    base_url: str
    api_key: str
    model: str
    timeout: float = 600.0
    max_tokens: int = 16384
    structured_output: str = "json_schema"  # or "tools"
    thinking_control: str = "chat_template_kwargs"  # or "none"
    reasoning_effort: Optional[str] = (
        None  # sent as reasoning_effort when thinking, if set
    )
    # Send the schemas' "maxLength" caps (honoured by grammar-constrained servers
    # such as oMLX). False strips them, for servers that reject the keyword.
    schema_length_limits: bool = True
    thinking_sampling: Dict[str, float] = field(
        default_factory=lambda: dict(THINKING_SAMPLING)
    )
    non_thinking_sampling: Dict[str, float] = field(
        default_factory=lambda: dict(NON_THINKING_SAMPLING)
    )

    @classmethod
    def resolve(
        cls,
        section: Optional[Dict[str, Any]] = None,
        *,
        role: str = "generation",
        fallback: Optional["LLMSettings"] = None,
        overrides: Optional[Dict[str, Any]] = None,
        environ: Optional[Dict[str, str]] = None,
    ) -> "LLMSettings":
        """Resolve settings with precedence CLI overrides > env vars > config > fallback.

        Env vars: ``AHLINGO_LLM_BASE_URL`` / ``_API_KEY`` / ``_MODEL`` for
        generation, ``AHLINGO_VALIDATION_LLM_*`` for validation. Validation
        inherits every unset value from ``fallback`` (the generation settings),
        so by default it uses the same endpoint and model.
        """
        section = dict(section or {})
        overrides = {k: v for k, v in (overrides or {}).items() if v is not None}
        environ = os.environ if environ is None else environ
        prefix = ENV_PREFIXES.get(role, "AHLINGO_LLM_")

        def pick(key: str, env_key: str, legacy_key: Optional[str] = None):
            if key in overrides:
                return overrides[key]
            if environ.get(prefix + env_key):
                return environ[prefix + env_key]
            value = section.get(key)
            if value is None and legacy_key:
                value = section.get(legacy_key)
            if value is None and fallback is not None:
                value = getattr(fallback, key)
            return value

        base_url = pick("base_url", "BASE_URL", legacy_key="url")
        api_key = pick("api_key", "API_KEY") or ""
        model = pick("model", "MODEL")

        if not base_url:
            raise LLMConfigError(
                f"No {role} LLM base_url configured. Set llm.{role}.base_url in the "
                f"config, {prefix}BASE_URL, or the matching CLI flag."
            )
        if not model or str(model).strip().lower() == "auto":
            raise LLMConfigError(
                f"No {role} model configured (got {model!r}). Set llm.{role}.model "
                f"in the config, {prefix}MODEL, or the matching CLI flag. 'auto' is "
                f"not supported: servers often list unrelated models (e.g. TTS) first."
            )

        def num(key, default, conv=float):
            if key in overrides:
                return conv(overrides[key])
            if environ.get(prefix + key.upper()):
                return conv(environ[prefix + key.upper()])
            if section.get(key) is not None:
                return conv(section[key])
            if fallback is not None:
                return getattr(fallback, key)
            return default

        settings = cls(
            base_url=str(base_url),
            api_key=str(api_key),
            model=str(model),
            timeout=num("timeout", 600.0),
            max_tokens=num("max_tokens", 16384, int),
            structured_output=section.get(
                "structured_output",
                fallback.structured_output if fallback else "json_schema",
            ),
            thinking_control=section.get(
                "thinking_control",
                fallback.thinking_control if fallback else "chat_template_kwargs",
            ),
            reasoning_effort=section.get(
                "reasoning_effort", fallback.reasoning_effort if fallback else None
            ),
            schema_length_limits=bool(
                section.get(
                    "schema_length_limits",
                    fallback.schema_length_limits if fallback else True,
                )
            ),
        )
        for key in ("thinking_sampling", "non_thinking_sampling"):
            base = dict(getattr(fallback, key)) if fallback else getattr(settings, key)
            base.update(section.get(key) or {})
            setattr(settings, key, base)
        return settings

    def describe(self) -> str:
        return f"{self.model} @ {self.base_url}"


@dataclass
class CallRecord:
    """Accounting for one logical ``generate`` call (including repair turns)."""

    schema: str
    thinking: bool
    requests: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    cached_tokens: int = 0
    seconds: float = 0.0
    parse_failures: int = 0
    request_errors: int = 0
    truncated: int = 0
    success: bool = False
    error: str = ""


class UsageTracker:
    """Thread-safe running totals across all calls of a client."""

    FIELDS = (
        "calls",
        "requests",
        "prompt_tokens",
        "completion_tokens",
        "reasoning_tokens",
        "cached_tokens",
        "seconds",
        "parse_failures",
        "request_errors",
        "truncated",
        "failed_calls",
    )

    def __init__(self):
        self._lock = threading.Lock()
        self.totals: Dict[str, float] = {k: 0 for k in self.FIELDS}

    def add(self, rec: CallRecord):
        with self._lock:
            t = self.totals
            t["calls"] += 1
            t["requests"] += rec.requests
            t["prompt_tokens"] += rec.prompt_tokens
            t["completion_tokens"] += rec.completion_tokens
            t["reasoning_tokens"] += rec.reasoning_tokens
            t["cached_tokens"] += rec.cached_tokens
            t["seconds"] += rec.seconds
            t["parse_failures"] += rec.parse_failures
            t["request_errors"] += rec.request_errors
            t["truncated"] += rec.truncated
            t["failed_calls"] += 0 if rec.success else 1

    def snapshot(self) -> Dict[str, float]:
        with self._lock:
            return dict(self.totals)


def _strip_think(text: str) -> str:
    if not text:
        return text
    return re.sub(
        r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE
    ).strip()


def extract_json(text: str) -> Any:
    """Parse JSON from model content, tolerating think blocks, fences and prose."""
    text = _strip_think(text or "").strip()
    if not text:
        raise ValueError("empty response")
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    decoder = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch in "{[":
            try:
                obj, _ = decoder.raw_decode(text[i:])
                return obj
            except json.JSONDecodeError:
                continue
    raise ValueError("no JSON object found in response")


def _format_validation_error(exc: Exception, limit: int = 12) -> str:
    if isinstance(exc, ValidationError):
        parts = []
        for err in exc.errors()[:limit]:
            loc = ".".join(str(p) for p in err.get("loc", ()))
            parts.append(f"{loc}: {err.get('msg')}")
        more = len(exc.errors()) - limit
        if more > 0:
            parts.append(f"... and {more} more")
        return "; ".join(parts)
    return str(exc)


class LLMClient:
    """Schema-constrained generation against an OpenAI-compatible endpoint."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        debug: bool = False,
        no_think: bool = True,
        settings: Optional[LLMSettings] = None,
    ):
        if settings is None:
            settings = LLMSettings.resolve(
                {"base_url": base_url, "api_key": api_key, "model": model},
                environ={},
            )
        self.settings = settings
        self.client = openai.OpenAI(
            base_url=settings.base_url,
            # The SDK insists on a non-empty key; keyless servers ignore it.
            api_key=settings.api_key or "unused",
            timeout=settings.timeout,
            max_retries=1,
        )
        self.debug = debug
        # Default thinking mode for calls that don't specify one.
        self.default_thinking = not no_think
        self.usage = UsageTracker()
        self._mode = settings.structured_output
        self._mode_lock = threading.Lock()

    @property
    def model(self) -> str:
        return self.settings.model

    def verify_model(self) -> None:
        """Error clearly if the configured model is not served by the endpoint.

        Servers that do not implement ``/models`` are tolerated with a warning.
        """
        try:
            served = [m.id for m in self.client.models.list().data]
        except Exception as exc:  # pragma: no cover - network dependent
            logging.warning(
                "Could not list models at %s (%s); assuming %r is available.",
                self.settings.base_url,
                exc,
                self.model,
            )
            return
        if self.model not in served:
            raise LLMConfigError(
                f"Model {self.model!r} is not served by {self.settings.base_url}. "
                f"Available models: {', '.join(served) or '(none)'}"
            )

    # ------------------------------------------------------------------ calls
    def _request_kwargs(
        self,
        schema: Type[BaseModel],
        messages: List[Dict[str, str]],
        thinking: bool,
        temperature: Optional[float],
        max_tokens: Optional[int],
        mode: str,
    ) -> Dict[str, Any]:
        sampling = dict(
            self.settings.thinking_sampling
            if thinking
            else self.settings.non_thinking_sampling
        )
        if temperature is not None:
            sampling["temperature"] = temperature
        extra_body: Dict[str, Any] = {}
        if self.settings.thinking_control == "chat_template_kwargs":
            extra_body["chat_template_kwargs"] = {"enable_thinking": bool(thinking)}
        if "top_k" in sampling:
            extra_body["top_k"] = sampling.pop("top_k")
        kwargs: Dict[str, Any] = dict(
            model=self.model,
            messages=messages,
            max_tokens=max_tokens or self.settings.max_tokens,
            temperature=sampling.pop("temperature"),
            top_p=sampling.pop("top_p", None),
            presence_penalty=sampling.pop("presence_penalty", None),
            extra_body={**extra_body, **sampling},
        )
        if thinking and self.settings.reasoning_effort:
            kwargs["reasoning_effort"] = self.settings.reasoning_effort
        kwargs = {k: v for k, v in kwargs.items() if v is not None}
        json_schema = schema.model_json_schema()
        if not self.settings.schema_length_limits:
            json_schema = _strip_keys(json_schema, ("maxLength",))
        if mode == "json_schema":
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": schema.__name__,
                    "schema": json_schema,
                    "strict": True,
                },
            }
        else:
            kwargs["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": _TOOL_NAME,
                        "description": f"Submit the {schema.__name__} result.",
                        "parameters": json_schema,
                    },
                }
            ]
            kwargs["tool_choice"] = {
                "type": "function",
                "function": {"name": _TOOL_NAME},
            }
        return kwargs

    def generate(
        self,
        schema: Type[T],
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: Optional[float] = None,
        max_retries: int = 2,
        thinking: Optional[bool] = None,
        max_tokens: Optional[int] = None,
        record: Optional[CallRecord] = None,
    ) -> Optional[T]:
        """Generate an instance of ``schema``; None if no valid output after repairs.

        ``record`` (optional) receives per-call accounting (tokens, time, failures).
        """
        thinking = self.default_thinking if thinking is None else thinking
        rec = record if record is not None else CallRecord(schema.__name__, thinking)
        rec.schema, rec.thinking = schema.__name__, thinking
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        last_error: str = "no attempts made"
        result: Optional[T] = None
        start = time.time()

        for attempt in range(max_retries + 1):
            with self._mode_lock:
                mode = self._mode
            if mode == "tools" and len(messages) == 2:
                messages[-1] = {
                    "role": "user",
                    "content": user_prompt
                    + f"\n\nSubmit your answer by calling the {_TOOL_NAME} tool.",
                }
            kwargs = self._request_kwargs(
                schema, messages, thinking, temperature, max_tokens, mode
            )
            rec.requests += 1
            try:
                response = self.client.chat.completions.create(**kwargs)
            except openai.BadRequestError as exc:
                rec.request_errors += 1
                last_error = f"bad request: {exc}"
                if mode == "json_schema" and "response_format" in str(exc).lower():
                    logging.warning(
                        "Server rejected response_format json_schema; "
                        "falling back to tool-calling for the rest of the run."
                    )
                    with self._mode_lock:
                        self._mode = "tools"
                    continue
                logging.warning("LLM request rejected: %s", exc)
                continue
            except Exception as exc:
                rec.request_errors += 1
                last_error = f"request failed: {exc}"
                logging.warning(
                    "LLM request failed (attempt %d/%d): %s",
                    attempt + 1,
                    max_retries + 1,
                    exc,
                )
                continue

            usage = getattr(response, "usage", None)
            if usage is not None:
                rec.prompt_tokens += usage.prompt_tokens or 0
                rec.completion_tokens += usage.completion_tokens or 0
                details = getattr(usage, "completion_tokens_details", None)
                rec.reasoning_tokens += (
                    (getattr(details, "reasoning_tokens", 0) or 0) if details else 0
                )
                pdetails = getattr(usage, "prompt_tokens_details", None)
                rec.cached_tokens += (
                    (getattr(pdetails, "cached_tokens", 0) or 0) if pdetails else 0
                )

            choice = response.choices[0]
            message = choice.message
            tool_calls = getattr(message, "tool_calls", None)
            raw = (
                tool_calls[0].function.arguments
                if tool_calls
                else (message.content or "")
            )
            if choice.finish_reason == "length":
                rec.truncated += 1

            try:
                data = extract_json(raw)
                result = schema.model_validate(data)
                break
            except (ValueError, ValidationError) as exc:
                rec.parse_failures += 1
                last_error = _format_validation_error(exc)
                if choice.finish_reason == "length":
                    last_error = "output truncated at max_tokens; " + last_error
                if self.debug:
                    logging.error(
                        "Invalid %s (attempt %d): %s\nRaw: %.2000s",
                        schema.__name__,
                        attempt + 1,
                        last_error,
                        raw,
                    )

            if attempt < max_retries:
                messages = messages[:2] + [
                    {"role": "assistant", "content": str(raw or "")[:20000]},
                    {
                        "role": "user",
                        "content": (
                            "That output did not satisfy the required schema: "
                            f"{last_error}. Produce the complete corrected JSON again."
                        ),
                    },
                ]

        rec.seconds += time.time() - start
        rec.success = result is not None
        if result is None:
            rec.error = last_error
            logging.warning(
                "Failed to generate valid %s after %d request(s): %s",
                schema.__name__,
                rec.requests,
                last_error,
            )
        self.usage.add(rec)
        return result

    def usage_summary(self) -> Dict[str, Any]:
        return self.usage.snapshot()


def settings_as_dict(settings: LLMSettings) -> Dict[str, Any]:
    """Settings for logging, with the API key redacted."""
    d = asdict(settings)
    d["api_key"] = "***"
    return d


def load_llm_settings(
    config: Dict[str, Any],
    role: str = "generation",
    overrides: Optional[Dict[str, Any]] = None,
    generation_overrides: Optional[Dict[str, Any]] = None,
) -> LLMSettings:
    """Resolve settings for ``role`` from a generation config dict.

    Reads ``config["llm"][role]`` (legacy ``config["llm_servers"][role]`` with
    ``url`` is also accepted). Validation settings inherit from generation.
    """
    section = config.get("llm") or config.get("llm_servers") or {}
    gen = LLMSettings.resolve(
        section.get("generation"),
        role="generation",
        overrides=generation_overrides if role == "validation" else overrides,
    )
    if role == "generation":
        return gen
    return LLMSettings.resolve(
        section.get("validation"), role="validation", fallback=gen, overrides=overrides
    )
