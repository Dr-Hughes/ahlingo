# -*- coding: utf-8 -*-
"""LanguageTool filtering, pipeline integration of both quality layers, the
re-enrichment script and verdict field order. All offline: LanguageTool is
replaced by a fake tool (a live smoke test runs only with AHLINGO_LANGUAGETOOL=1)."""

import os
import sqlite3
from types import SimpleNamespace

import pytest

from database import enrich_vocabulary
from database.content_store import ContentStore
from generation.core.pipeline import PipelineSettings, Stats, UnitPipeline
from generation.core.quality_layers import DictionarySettings
from generation.models.curriculum_models import verdict_batch_model
from generation.utils import grammar_check
from generation.utils.grammar_check import GrammarChecker, GrammarSettings
from fakes import make_client, n_items, schema_of
from kaikki_fixture import A, build


# --------------------------------------------------------------------------
# A fake LanguageTool: flags configured substrings, records what it saw
# --------------------------------------------------------------------------
class FakeTool:
    def __init__(self, rules):
        self.rules = rules  # [(substring, rule_id, category)]
        self.seen = []
        self.language = "fr"
        self.disabled_rules = set()
        self.disabled_categories = set()

    def check(self, text):
        self.seen.append(text)
        out = []
        for sub, rule, cat in self.rules:
            i = text.find(sub)
            if i >= 0:
                out.append(
                    SimpleNamespace(
                        rule_id=rule,
                        category=cat,
                        message=f"bad '{sub}'",
                        offset=i,
                        error_length=len(sub),
                        context=text,
                        replacements=["fix"],
                        rule_issue_type="misspelling" if "SPELL" in rule else "grammar",
                    )
                )
        return out

    def close(self):
        pass


def checker(rules, **kw):
    gc = GrammarChecker(GrammarSettings(**kw))
    gc._tool = FakeTool(rules)
    gc._lt_lang = "fr"
    return gc


def test_stress_marks_stripped_before_checking():
    gc = checker([])
    gc.check_text(f"Я п'ю ка{A}ву.", "uk")
    assert gc._tool.seen == ["Я п'ю каву."]
    assert gc._tool.language == "uk-UA"  # languages.code mapped through language_map


def test_disabled_rules_categories_and_names_are_filtered():
    gc = checker(
        [
            ("Marie", "MORFOLOGIK_RULE_FR_FR", "TYPOS"),  # proper name mid-sentence
            (
                "Zorglub",
                "MORFOLOGIK_RULE_FR_FR",
                "TYPOS",
            ),  # speaker name (ignored per item)
            ("  ", "WHITESPACE_RULE", "TYPOGRAPHY"),  # disabled rule/category
            ("sont allé", "ACCORD_PP", "CAT_GRAMMAIRE"),  # real error, kept
        ]
    )
    item = {
        "turns": [
            {
                "speaker": "Zorglub",
                "message": "Bonjour  Marie, Zorglub et ils sont allé.",
            },
            {"speaker": "Marie", "message": "Oui."},
        ]
    }
    issues = gc.item_issues("conversations", item, "fr")
    assert (
        len(issues) == 1 and "ACCORD_PP" in issues[0] and "turn 1 message" in issues[0]
    )


def test_one_request_per_item_and_offsets_mapped_to_fields():
    gc = checker([("sont allé", "ACCORD_PP", "CAT_GRAMMAIRE")])
    item = {
        "turns": [
            {"speaker": "Léa", "message": "Bonjour."},
            {"speaker": "Paul", "message": "Ils sont allé là."},
        ]
    }
    ms = gc.item_matches("conversations", item, "fr")
    assert len(gc._tool.seen) == 1
    assert [(m.field, m.text) for m in ms] == [("turn 2 message", "sont allé")]


def test_item_texts_per_type():
    gc = checker([])
    assert gc.item_texts("translations", {"target": "x"}) == [("target", "x")]
    assert gc.item_texts(
        "fill_in_blank", {"sentence": "Je _ ici.", "correct_answer": "suis"}
    ) == [("full_sentence", "Je suis ici.")]
    assert [
        f
        for f, _ in gc.item_texts(
            "vocabulary", {"example_sentence": "a", "display_form": "b"}
        )
    ] == ["example_sentence"]


def test_unavailable_languagetool_degrades(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *a, **k):
        if name == "language_tool_python":
            raise ImportError("not installed")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    gc = GrammarChecker(GrammarSettings())
    assert gc.item_issues("translations", {"target": "Il sont allé."}, "fr") == []
    assert not gc.available


def test_settings_from_config():
    s = GrammarSettings.from_config(
        {
            "enabled": True,
            "extra_disabled_rules": ["X"],
            "language_map": {"fr": "fr-FR"},
        }
    )
    assert (
        "X" in s.disabled_rules
        and "WHITESPACE_RULE" in s.disabled_rules
        and s.language_map["fr"] == "fr-FR"
    )
    assert GrammarSettings.from_config(False).enabled is False
    ps = PipelineSettings.from_config(
        {
            "dictionary": {"enabled": True, "index_dir": "/x"},
            "languagetool": {"enabled": False},
        }
    )
    assert (
        ps.dictionary.enabled
        and ps.dictionary.index_dir == "/x"
        and not ps.languagetool.enabled
    )
    assert not PipelineSettings.from_config({}).languagetool.enabled


@pytest.mark.skipif(
    os.environ.get("AHLINGO_LANGUAGETOOL") != "1",
    reason="live LanguageTool (Java) only with AHLINGO_LANGUAGETOOL=1",
)
def test_live_languagetool():
    gc = GrammarChecker(GrammarSettings())
    try:
        assert any(
            "ILS_ONT" in i or "ACCORD" in i or "AGREEMENT" in i or "PPA" in i
            for i in gc.item_issues(
                "translations", {"target": "Il sont allé au marché."}, "fr"
            )
        )
        assert (
            gc.item_issues(
                "translations",
                {"target": "Je voudrais un café, s'il vous plaît."},
                "fr",
            )
            == []
        )
        assert (
            gc.item_issues(
                "translations", {"target": f"Я п'ю ка{A}ву вра{A}нці."}, "uk"
            )
            == []
        )
    finally:
        gc.close()


# --------------------------------------------------------------------------
# Pipeline integration (Ukrainian unit, fake LLM, tiny dictionary, fake LT)
# --------------------------------------------------------------------------
UK_VOCAB = [
    ("напій", "drink", f"напо{A}й", "masculine"),  # wrong stress -> dictionary fixes it
    ("кава", "coffee", f"кава{A}", "feminine"),  # wrong stress, validator doubts it
    ("гроші", "money", f"гроші{A}", "masculine"),  # wrong stress + gender
    ("вага", "weight", f"вага{A}", "feminine"),  # correct
    ("чай", "tea", "чай", "masculine"),  # not in the dictionary
    ("сік", "juice", "сік", "masculine"),  # not in the dictionary
]


class UkServer:
    def __init__(self):
        self.repairs = []

    def __call__(self, kw):
        sch = schema_of(kw)
        name = sch["name"]
        if "Curriculum" in name:
            return {
                "lessons": [
                    {
                        "lesson_number": 1,
                        "title": "Café",
                        "scenario": "At a café.",
                        "grammar_focus": "acc.",
                        "vocabulary": [
                            {
                                "lemma": w,
                                "display_form": w,
                                "english": en,
                                "part_of_speech": "noun",
                                "gender": g,
                                "plural": "",
                                "stressed": st,
                                "case_government": "",
                                "example_sentence": f"Це {w}.",
                                "example_translation": f"This is {en}.",
                            }
                            for w, en, st, g in UK_VOCAB
                        ],
                    }
                ]
            }
        n = (
            n_items(sch, "verdicts")
            if "verdicts" in sch["schema"]["properties"]
            else n_items(sch, "items")
        )
        if "VerdictBatch" in name:
            # the same-model validator doubts every stress mark
            return {
                "verdicts": [
                    {
                        "index": i + 1,
                        "issues": [],
                        "stress_correct": False,
                        "case_note_correct": True,
                        "score": 8,
                        "acceptable": True,
                    }
                    for i in range(n)
                ]
            }
        if name.startswith("TranslationItemBatch"):
            self.repairs.append(kw["messages"][1]["content"])
            fixed = len(self.repairs) > 1
            return {
                "items": [
                    {
                        "lesson_number": 1,
                        "grammar_note": "x",
                        "vocabulary_used": ["кава"],
                        "english": "I drink coffee.",
                        "target": "Я п'ю каву." if fixed else "Я п'є каву.",
                    }
                    for _ in range(n)
                ]
            }
        raise AssertionError(name)


def test_pipeline_dictionary_and_languagetool(tmp_path, monkeypatch):
    idx = build(tmp_path)
    fake = FakeTool([("п'є", "UK_VERB_AGREEMENT", "GRAMMAR")])
    monkeypatch.setattr(grammar_check, "_CHECKERS", {})
    s = PipelineSettings()
    s.lessons_per_unit, s.vocab_per_lesson, s.min_pairs = 1, 6, 5
    s.vocab_overgenerate = 0  # the fake server always returns exactly 6 words
    s.dictionary = DictionarySettings(enabled=True, index_dir=str(idx))
    s.languagetool = GrammarSettings(enabled=True)
    server = UkServer()
    client = make_client(server)
    store = ContentStore(str(tmp_path / "uk.db"))
    stats = Stats()
    pipe = UnitPipeline(
        client,
        client,
        s,
        "Ukrainian",
        "beginner",
        "Food",
        store=store,
        stats=stats,
        log=lambda m: None,
    )
    pipe.quality.grammar._tool = fake
    pipe.quality.grammar._lt_lang = "uk-UA"
    failures = pipe.run(["pairs", "translations"])
    assert failures == []
    con = sqlite3.connect(tmp_path / "uk.db")
    rows = {
        r[0]: r[1:]
        for r in con.execute(
            "SELECT display_form, stressed, gender, dict_verified, dict_source, ipa FROM vocabulary"
        )
    }
    # dictionary stress replaces the model's and survives the validator's doubt
    assert (
        rows["напій"][0] == f"напі{A}й"
        and rows["кава"][0] == f"ка{A}ва"
        and rows["гроші"][0] == f"гро{A}ші"
    )
    assert rows["гроші"][1] == "plural_only"
    assert (
        rows["напій"][2] == 1
        and rows["напій"][3].startswith("en.wiktionary")
        and rows["напій"][4]
    )
    # not in the dictionary: old behaviour (validator doubt -> NULL), no provenance
    assert rows["чай"][0] is None and rows["чай"][2] is None
    # pairs inherit the verified stress
    pairs = dict(
        con.execute(
            "SELECT language_2_content, language_2_stressed FROM pair_exercises"
        )
    )
    assert pairs["кава"] == f"ка{A}ва"
    # LanguageTool rejected the first translation; the repair prompt carried its message
    assert stats.counts["translations.grammar_failures"] == 1
    assert "UK_VERB_AGREEMENT" in server.repairs[1]
    assert (
        con.execute("SELECT language_2_content FROM translation_exercises").fetchone()[
            0
        ]
        == "Я п'ю каву."
    )
    assert stats.counts["vocabulary.dict_corrected_stressed"] == 3


# --------------------------------------------------------------------------
# Re-enrichment of an existing DB
# --------------------------------------------------------------------------
def test_enrich_existing_db(tmp_path):
    idx = build(tmp_path)
    db = str(tmp_path / "old.db")
    store = ContentStore(db)
    lessons = [
        {
            "lesson_number": 1,
            "title": "t",
            "scenario": "s",
            "grammar_focus": "g",
            "vocabulary": [
                {
                    "lemma": "кава",
                    "display_form": "кава",
                    "english": "coffee",
                    "part_of_speech": "noun",
                    "gender": "feminine",
                    "stressed": f"кава{A}",
                    "example_sentence": "Це кава.",
                    "example_translation": "x",
                },
                {
                    "lemma": "чай",
                    "display_form": "чай",
                    "english": "tea",
                    "part_of_speech": "noun",
                    "gender": "masculine",
                    "stressed": None,
                    "example_sentence": "Це чай.",
                    "example_translation": "x",
                },
            ],
        }
    ]
    store.save_lessons("Ukrainian", "beginner", "Food", lessons)
    vocab = [
        dict(r)
        for r in store.load_lessons("Ukrainian", "beginner", "Food")[0]["vocabulary"]
    ]
    store.save_exercises(
        "Ukrainian",
        "beginner",
        "Food",
        "pairs",
        [{"lesson_number": 1, "item": {}, "vocabulary": vocab, "score": 8}],
    )
    store.close()
    # dry run writes nothing
    enrich_vocabulary.main(["--db", db, "--index-dir", str(idx)])
    con = sqlite3.connect(db)
    assert (
        con.execute("SELECT stressed FROM vocabulary WHERE lemma='кава'").fetchone()[0]
        == f"кава{A}"
    )
    con.close()
    enrich_vocabulary.main(["--db", db, "--index-dir", str(idx), "--apply"])
    con = sqlite3.connect(db)
    assert con.execute(
        "SELECT stressed, dict_verified FROM vocabulary WHERE lemma='кава'"
    ).fetchone() == (f"ка{A}ва", 1)
    assert con.execute(
        "SELECT stressed, dict_verified FROM vocabulary WHERE lemma='чай'"
    ).fetchone() == (None, None)
    assert (
        con.execute(
            "SELECT language_2_stressed FROM pair_exercises WHERE language_2_content='кава'"
        ).fetchone()[0]
        == f"ка{A}ва"
    )


# --------------------------------------------------------------------------
# Verdict field order (constrained decoding writes fields in schema order)
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "etype,lang,flags",
    [
        ("vocabulary", "Ukrainian", ["stress_correct", "case_note_correct"]),
        ("fill_in_blank", "", ["unambiguous"]),
        ("translations", "", []),
    ],
)
def test_verdict_flags_before_score_and_acceptable(etype, lang, flags):
    schema = verdict_batch_model(etype, 2, lang).model_json_schema()
    props = list(next(iter(schema["$defs"].values()))["properties"])
    assert props == ["index", "issues"] + flags + ["score", "acceptable"]
