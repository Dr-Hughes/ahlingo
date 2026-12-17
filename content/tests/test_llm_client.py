# -*- coding: utf-8 -*-
"""LLMClient / LLMSettings tests against a fake OpenAI-compatible server."""

import json

import openai
import pytest
from pydantic import BaseModel, Field

from generation.core.llm_client import (
    LLMConfigError,
    LLMSettings,
    extract_json,
    load_llm_settings,
)
from fakes import make_client


class Thing(BaseModel):
    name: str
    count: int = Field(ge=1)


CFG = {
    "llm": {
        "generation": {
            "base_url": "http://cfg/v1",
            "api_key": "cfg-key",
            "model": "cfg-model",
        },
        "validation": {},
    }
}


class TestSettings:
    def test_config_values(self):
        s = load_llm_settings(CFG, "generation")
        assert (s.base_url, s.api_key, s.model) == (
            "http://cfg/v1",
            "cfg-key",
            "cfg-model",
        )

    def test_env_overrides_config_and_cli_overrides_env(self, monkeypatch):
        monkeypatch.setenv("AHLINGO_LLM_MODEL", "env-model")
        monkeypatch.setenv("AHLINGO_LLM_BASE_URL", "http://env/v1")
        s = load_llm_settings(CFG, "generation")
        assert s.model == "env-model" and s.base_url == "http://env/v1"
        s = load_llm_settings(CFG, "generation", overrides={"model": "cli-model"})
        assert s.model == "cli-model"

    def test_validation_inherits_generation(self, monkeypatch):
        monkeypatch.delenv("AHLINGO_LLM_MODEL", raising=False)
        v = load_llm_settings(CFG, "validation")
        assert v.model == "cfg-model" and v.base_url == "http://cfg/v1"
        monkeypatch.setenv("AHLINGO_VALIDATION_LLM_MODEL", "judge")
        v = load_llm_settings(CFG, "validation")
        assert v.model == "judge" and v.base_url == "http://cfg/v1"

    def test_auto_and_missing_model_rejected(self):
        with pytest.raises(LLMConfigError):
            LLMSettings.resolve({"base_url": "http://x", "model": "auto"}, environ={})
        with pytest.raises(LLMConfigError):
            LLMSettings.resolve({"base_url": "http://x"}, environ={})
        with pytest.raises(LLMConfigError):
            LLMSettings.resolve({"model": "m"}, environ={})

    def test_empty_api_key_allowed(self):
        s = LLMSettings.resolve({"base_url": "http://x", "model": "m"}, environ={})
        assert s.api_key == ""
        from generation.core.llm_client import LLMClient

        LLMClient(settings=s)  # SDK gets an internal placeholder

    def test_legacy_llm_servers_section(self):
        s = load_llm_settings(
            {"llm_servers": {"generation": {"url": "http://old/v1", "model": "m"}}}
        )
        assert s.base_url == "http://old/v1"

    def test_verify_model(self):
        client = make_client(lambda kw: "{}", models=("Kokoro-TTS", "test-model"))
        client.verify_model()
        client2 = make_client(lambda kw: "{}", models=("Kokoro-TTS",))
        with pytest.raises(LLMConfigError, match="not served"):
            client2.verify_model()


class TestExtractJson:
    def test_variants(self):
        assert extract_json('{"a": 1}') == {"a": 1}
        assert extract_json('<think>hmm</think>\n```json\n{"a": 2}\n```') == {"a": 2}
        assert extract_json('Sure! Here it is: {"a": 3} hope that helps') == {"a": 3}
        with pytest.raises(ValueError):
            extract_json("no json here")


class TestGenerate:
    def test_json_schema_mode_and_sampling(self):
        client = make_client(lambda kw: {"name": "x", "count": 2})
        out = client.generate(Thing, system_prompt="s", user_prompt="u", thinking=False)
        assert out == Thing(name="x", count=2)
        kw = client.fake.calls[0]
        assert kw["response_format"]["type"] == "json_schema"
        assert kw["extra_body"]["chat_template_kwargs"] == {"enable_thinking": False}
        assert (
            kw["temperature"] == 0.7
            and kw["top_p"] == 0.8
            and kw["presence_penalty"] == 1.5
        )
        assert kw["extra_body"]["top_k"] == 20
        assert "tools" not in kw

    def test_thinking_profile(self):
        client = make_client(lambda kw: {"name": "x", "count": 2})
        client.generate(Thing, system_prompt="s", user_prompt="u", thinking=True)
        kw = client.fake.calls[0]
        assert kw["extra_body"]["chat_template_kwargs"] == {"enable_thinking": True}
        assert (
            kw["temperature"] == 1.0
            and kw["top_p"] == 0.95
            and kw["presence_penalty"] == 0.0
        )

    def test_repair_loop_feeds_back_error(self):
        responses = iter([{"name": "x", "count": 0}, {"name": "x", "count": 3}])
        client = make_client(lambda kw: next(responses))
        out = client.generate(Thing, system_prompt="s", user_prompt="u")
        assert out.count == 3
        second = client.fake.calls[1]["messages"]
        assert second[-1]["role"] == "user" and "count" in second[-1]["content"]
        usage = client.usage_summary()
        assert (
            usage["requests"] == 2
            and usage["parse_failures"] == 1
            and usage["calls"] == 1
        )

    def test_returns_none_after_retries(self):
        client = make_client(lambda kw: "not json")
        assert (
            client.generate(Thing, system_prompt="s", user_prompt="u", max_retries=1)
            is None
        )
        assert len(client.fake.calls) == 2

    def test_tools_mode_parses_tool_call_or_content(self):
        client = make_client(
            lambda kw: ("", json.dumps({"name": "t", "count": 1})),
            structured_output="tools",
        )
        assert client.generate(Thing, system_prompt="s", user_prompt="u").name == "t"
        kw = client.fake.calls[0]
        assert kw["tool_choice"]["function"]["name"] == "submit_result"
        # Server ignoring the forced tool call and answering in content is salvaged.
        client = make_client(
            lambda kw: 'Here: {"name": "c", "count": 1}', structured_output="tools"
        )
        assert client.generate(Thing, system_prompt="s", user_prompt="u").name == "c"

    def test_falls_back_to_tools_when_response_format_rejected(self):
        def handler(kw):
            if "response_format" in kw:
                err = openai.BadRequestError.__new__(openai.BadRequestError)
                Exception.__init__(err, "response_format json_schema not supported")
                return err
            return ("", json.dumps({"name": "t", "count": 1}))

        client = make_client(handler)
        assert client.generate(Thing, system_prompt="s", user_prompt="u").name == "t"
        assert "tools" in client.fake.calls[-1]


def test_schema_length_caps_sent_but_not_enforced_and_strippable():
    """maxLength caps go to the server (oMLX honours them) but never fail parsing;
    schema_length_limits=false strips them for servers that reject the keyword."""
    from generation.models.curriculum_models import exercise_batch_model

    schema = exercise_batch_model("translations", 1)
    long_note = "word " * 400
    reply = {
        "items": [
            {
                "lesson_number": 1,
                "grammar_note": long_note,
                "vocabulary_used": [],
                "english": "Hi.",
                "target": "Salut.",
            }
        ]
    }
    client = make_client(lambda kw: reply)
    out = client.generate(schema, system_prompt="s", user_prompt="u")
    assert out is not None and out.items[0].grammar_note.startswith("word")
    sent = json.dumps(client.fake.calls[0]["response_format"])
    assert '"maxLength"' in sent

    client = make_client(lambda kw: reply, schema_length_limits=False)
    client.generate(schema, system_prompt="s", user_prompt="u")
    assert "maxLength" not in json.dumps(client.fake.calls[0]["response_format"])
    s = load_llm_settings(
        {
            "llm": {
                "generation": {
                    "base_url": "u",
                    "model": "m",
                    "schema_length_limits": False,
                },
                "validation": {},
            }
        },
        "validation",
    )
    assert s.schema_length_limits is False  # inherited by validation
