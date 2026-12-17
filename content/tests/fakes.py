# -*- coding: utf-8 -*-
"""A fake OpenAI-compatible client for offline tests."""

import json
from types import SimpleNamespace
from typing import Callable, Dict, List, Optional

from generation.core.llm_client import LLMClient, LLMSettings


def _response(
    content: Optional[str], tool_args: Optional[str] = None, finish: str = "stop"
):
    tool_calls = None
    if tool_args is not None:
        tool_calls = [
            SimpleNamespace(
                function=SimpleNamespace(name="submit_result", arguments=tool_args)
            )
        ]
    msg = SimpleNamespace(content=content, tool_calls=tool_calls)
    usage = SimpleNamespace(
        prompt_tokens=100,
        completion_tokens=20,
        completion_tokens_details=SimpleNamespace(reasoning_tokens=5),
        prompt_tokens_details=SimpleNamespace(cached_tokens=50),
    )
    return SimpleNamespace(
        choices=[SimpleNamespace(message=msg, finish_reason=finish)], usage=usage
    )


class FakeCompletions:
    """``handler(kwargs) -> str | (content, tool_args) | Exception``."""

    def __init__(self, handler: Callable):
        self.handler = handler
        self.calls: List[Dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        out = self.handler(kwargs)
        if isinstance(out, Exception):
            raise out
        if isinstance(out, tuple):
            return _response(*out)
        if not isinstance(out, str):
            out = json.dumps(out, ensure_ascii=False)
        return _response(out)


def make_client(handler: Callable, models=("test-model",), **settings_kw) -> LLMClient:
    settings = LLMSettings(
        base_url="http://fake/v1", api_key="x", model="test-model", **settings_kw
    )
    client = LLMClient(settings=settings)
    fake = FakeCompletions(handler)
    client.client = SimpleNamespace(
        chat=SimpleNamespace(completions=fake),
        models=SimpleNamespace(
            list=lambda: SimpleNamespace(data=[SimpleNamespace(id=m) for m in models])
        ),
    )
    client.fake = fake
    return client


def schema_of(kwargs) -> Dict:
    rf = kwargs.get("response_format")
    if rf:
        return rf["json_schema"]
    tool = kwargs["tools"][0]["function"]
    return {"name": tool["description"], "schema": tool["parameters"]}


def n_items(schema: Dict, key: str) -> int:
    return schema["schema"]["properties"][key]["minItems"]
