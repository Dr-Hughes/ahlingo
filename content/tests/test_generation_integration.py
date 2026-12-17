#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Integration test against a real OpenAI-compatible server.

Skipped unless AHLINGO_INTEGRATION=1. Endpoint/model come from the config,
overridable with AHLINGO_LLM_BASE_URL / AHLINGO_LLM_API_KEY / AHLINGO_LLM_MODEL.

    AHLINGO_INTEGRATION=1 uv run pytest content/tests/test_generation_integration.py -v -s
"""

import json
import os
import sqlite3
from pathlib import Path

import pytest

from database.content_store import ContentStore
from generation.core.llm_client import LLMClient, load_llm_settings
from generation.core.pipeline import PipelineSettings, Stats, UnitPipeline

pytestmark = pytest.mark.skipif(
    os.environ.get("AHLINGO_INTEGRATION") != "1",
    reason="set AHLINGO_INTEGRATION=1 to run against a live LLM server",
)

CONFIG = (
    Path(__file__).resolve().parent.parent
    / "generation/config/database_generation.json"
)


@pytest.fixture(scope="module")
def client():
    cfg = json.loads(CONFIG.read_text())
    c = LLMClient(settings=load_llm_settings(cfg, "generation"))
    c.verify_model()
    return c


def test_one_lesson_end_to_end(client, tmp_path):
    s = PipelineSettings()
    s.lessons_per_unit = 1
    db = tmp_path / "it.db"
    pipe = UnitPipeline(
        client,
        client,
        s,
        "French",
        "beginner",
        "Food, drinks, and restaurants",
        store=ContentStore(str(db)),
        stats=Stats(),
    )
    pipe.run(["pairs", "conversations", "translations", "fill_in_blank"])
    con = sqlite3.connect(db)
    types = {r[0] for r in con.execute("SELECT exercise_type FROM exercises_info")}
    print(pipe.stats.as_dict())
    assert types, "nothing was accepted"
    for sentence, pos in con.execute(
        "SELECT sentence, blank_position FROM fill_in_blank_exercises"
    ):
        assert sentence.count("_") == 1 and "_" in sentence.split()[pos]
