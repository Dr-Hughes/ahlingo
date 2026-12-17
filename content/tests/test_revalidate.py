# -*- coding: utf-8 -*-
"""Offline tests for database/revalidate_exercises.py (fake LLM server)."""

import json
import sqlite3

import pytest

from database import revalidate_exercises as rv
from generation.core.pipeline import PipelineSettings
from fakes import make_client, n_items, schema_of
from test_pipeline import Server, run_unit

UNIT = ("French", "Beginner", "Food, drinks, and restaurants")


@pytest.fixture
def db(tmp_path):
    s = PipelineSettings()
    s.lessons_per_unit = 3
    s.batch_sizes = {
        "vocabulary": 3,
        "conversations": 3,
        "translations": 3,
        "fill_in_blank": 3,
    }
    run_unit(tmp_path, s, types=("pairs", "translations", "fill_in_blank"))
    path = tmp_path / "t.db"
    con = sqlite3.connect(path)
    # A user attempt on lesson 2's gap-fill: must go with the exercise.
    ex2 = con.execute(
        "SELECT id FROM exercises_info WHERE exercise_type='fill_in_blank' AND lesson_order=2"
    ).fetchone()[0]
    con.execute("INSERT INTO users (name) VALUES ('u')")
    con.execute(
        "INSERT INTO user_exercise_attempts (user_id, exercise_id, is_correct, attempt_date) "
        "VALUES (1, ?, 0, CURRENT_TIMESTAMP)",
        (ex2,),
    )
    con.execute(
        "INSERT OR IGNORE INTO exercise_vocabulary (exercise_id, vocabulary_id) VALUES (?, 1)",
        (ex2,),
    )
    con.commit()
    con.close()
    return path


def verdict_server(reject_sentence_idx=(2,), no_verdict=False):
    """Rejects the n-th item (1-based) of every fill-in-blank batch as ambiguous."""
    calls = []

    def handler(kw):
        sch = schema_of(kw)
        calls.append(kw)
        assert sch["name"].startswith("FillInBlankVerdictBatch")
        n = n_items(sch, "verdicts")
        if no_verdict:
            return "not json"
        return {
            "verdicts": [
                {
                    "index": i,
                    "issues": (
                        [] if i not in reject_sentence_idx else ["'pain' also fits"]
                    ),
                    "score": 8,
                    "acceptable": True,
                    "unambiguous": i not in reject_sentence_idx,
                }
                for i in range(1, n + 1)
            ]
        }

    return handler, calls


def test_load_items_groups_per_unit(db):
    con = sqlite3.connect(db)
    units = rv.load_items(con, "fill_in_blank")
    assert list(units) == [UNIT]
    items = units[UNIT]
    assert len(items) == 3
    assert all(
        it["sentence"].count("_") == 1 and it["correct_answer"] and it["translation"]
        for it in items
    )
    assert [it["_meta"]["lesson_order"] for it in items] == [1, 2, 3]
    assert rv.load_items(con, "fill_in_blank", languages=["Ukrainian"]) == {}
    assert len(rv.load_items(con, "translations", levels=["beginner"])[UNIT]) == 3


def test_revalidate_uses_pipeline_validator_with_thinking(db):
    handler, calls = verdict_server()
    client = make_client(handler)
    units = rv.load_items(sqlite3.connect(db), "fill_in_blank")
    results = rv.revalidate(
        client, "fill_in_blank", units, thinking=True, batch_size=2, log=lambda m: None
    )
    assert [r["status"] for r in results] == ["pass", "reject", "pass"]
    rej = results[1]
    assert rej["lesson_order"] == 2 and any("ambiguous" in i for i in rej["issues"])
    assert len(calls) == 2  # batches of 2 + 1
    assert all(
        c["extra_body"]["chat_template_kwargs"]["enable_thinking"] is True
        for c in calls
    )
    prompt = calls[0]["messages"][1]["content"]
    assert "unambiguous=false" in prompt and "Correct answer:" in prompt


def test_apply_deletes_everything_keyed_on_rejected(db):
    handler, _ = verdict_server()
    con = sqlite3.connect(db)
    results = rv.revalidate(
        make_client(handler),
        "fill_in_blank",
        rv.load_items(con, "fill_in_blank"),
        log=lambda m: None,
    )
    rej = [r["exercise_id"] for r in results if r["status"] == "reject"]
    assert len(rej) == 1
    assert (
        con.execute(
            "SELECT COUNT(*) FROM exercise_vocabulary WHERE exercise_id=?", rej
        ).fetchone()[0]
        > 0
    )
    before = con.execute("SELECT COUNT(*) FROM exercises_info").fetchone()[0]

    counts = rv.apply_results(con, results)
    assert counts["exercises_info"] == 1 and counts["fill_in_blank_exercises"] == 1
    assert counts["user_exercise_attempts"] == 1 and counts["scores_updated"] == 2
    for t in rv.exercise_id_tables(con):
        assert (
            con.execute(
                f"SELECT COUNT(*) FROM {t} WHERE exercise_id=?", rej
            ).fetchone()[0]
            == 0
        )
    assert (
        con.execute("SELECT COUNT(*) FROM exercises_info").fetchone()[0] == before - 1
    )
    # Other types and the lesson/vocabulary are untouched.
    assert (
        con.execute(
            "SELECT COUNT(*) FROM exercises_info WHERE exercise_type!='fill_in_blank'"
        ).fetchone()[0]
        == 6
    )
    assert con.execute("SELECT COUNT(*) FROM lessons").fetchone()[0] == 3
    passed = con.execute(
        "SELECT has_been_validated, quality_score FROM exercises_info WHERE exercise_type='fill_in_blank'"
    ).fetchall()
    assert passed == [(1, 8), (1, 8)]


def test_regeneration_refills_only_deleted_lesson(db, tmp_path):
    handler, _ = verdict_server()
    con = sqlite3.connect(db)
    rv.apply_results(
        con,
        rv.revalidate(
            make_client(handler),
            "fill_in_blank",
            rv.load_items(con, "fill_in_blank"),
            log=lambda m: None,
        ),
    )
    con.close()
    s = PipelineSettings()
    s.lessons_per_unit = 3
    server = Server()
    pipe, store, server, failures = run_unit(
        tmp_path, s, server, types=("pairs", "translations", "fill_in_blank")
    )
    assert not any("Curriculum" in n or "Translation" in n for n in server.names)
    con = sqlite3.connect(db)
    rows = con.execute(
        "SELECT lesson_order, COUNT(*) FROM exercises_info WHERE exercise_type='fill_in_blank' GROUP BY 1"
    ).fetchall()
    assert rows == [(1, 1), (2, 1), (3, 1)]


def test_no_verdict_leaves_item_untouched(db):
    handler, _ = verdict_server(no_verdict=True)
    con = sqlite3.connect(db)
    results = rv.revalidate(
        make_client(handler),
        "fill_in_blank",
        rv.load_items(con, "fill_in_blank"),
        log=lambda m: None,
    )
    assert {r["status"] for r in results} == {"error"}
    counts = rv.apply_results(con, results)
    assert counts.get("exercises_info", 0) == 0 and counts["scores_updated"] == 0
    assert (
        con.execute("SELECT COUNT(*) FROM fill_in_blank_exercises").fetchone()[0] == 3
    )


def test_cli_dry_run_then_apply_from_report(db, tmp_path):
    handler, _ = verdict_server()
    con = sqlite3.connect(db)
    results = rv.revalidate(
        make_client(handler),
        "fill_in_blank",
        rv.load_items(con, "fill_in_blank"),
        log=lambda m: None,
    )
    con.close()
    prev = tmp_path / "prev.json"
    prev.write_text(json.dumps({"settings": {}, "results": results}))
    out = tmp_path / "out.json"
    # Dry run (default): nothing changes.
    assert (
        rv.main(["--db", str(db), "--from-report", str(prev), "--report", str(out)])
        == 0
    )
    con = sqlite3.connect(db)
    assert (
        con.execute("SELECT COUNT(*) FROM fill_in_blank_exercises").fetchone()[0] == 3
    )
    con.close()
    assert (
        rv.main(
            [
                "--db",
                str(db),
                "--from-report",
                str(prev),
                "--report",
                str(out),
                "--apply",
            ]
        )
        == 0
    )
    con = sqlite3.connect(db)
    assert (
        con.execute("SELECT COUNT(*) FROM fill_in_blank_exercises").fetchone()[0] == 2
    )
    rep = json.loads(out.read_text())
    assert rep["applied"]["exercises_info"] == 1
    assert rep["summary"]["French/Beginner"] == {"checked": 3, "pass": 2, "reject": 1}
