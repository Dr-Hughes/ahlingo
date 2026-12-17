# -*- coding: utf-8 -*-
"""End-to-end pipeline + ContentStore + split-script tests with a fake LLM server."""

import json
import sqlite3

import pytest

from database.content_store import ContentStore, make_lesson_id
from database.database_manager import LanguageDB
from database import split_database
from generation.core.pipeline import PipelineSettings, Stats, UnitPipeline
from fakes import make_client, n_items, schema_of

import generate_content

FR_NOUNS = [
    ("café", "le café", "coffee", "masculine"),
    ("thé", "le thé", "tea", "masculine"),
    ("pain", "le pain", "bread", "masculine"),
    ("fromage", "le fromage", "cheese", "masculine"),
    ("pomme", "la pomme", "apple", "feminine"),
    ("soupe", "la soupe", "soup", "feminine"),
    ("addition", "l'addition", "the bill", "feminine"),
    ("table", "la table", "table", "feminine"),
    ("serveur", "le serveur", "waiter", "masculine"),
    ("menu", "le menu", "menu", "masculine"),
    ("verre", "le verre", "glass", "masculine"),
    ("eau", "l'eau", "water", "feminine"),
    ("sucre", "le sucre", "sugar", "masculine"),
    ("lait", "le lait", "milk", "masculine"),
    ("beurre", "le beurre", "butter", "masculine"),
    ("vin", "le vin", "wine", "masculine"),
    ("salade", "la salade", "salad", "feminine"),
    ("tarte", "la tarte", "tart", "feminine"),
    ("assiette", "l'assiette", "plate", "feminine"),
    ("cuillère", "la cuillère", "spoon", "feminine"),
    ("couteau", "le couteau", "knife", "masculine"),
    ("fourchette", "la fourchette", "fork", "feminine"),
    ("poivre", "le poivre", "pepper", "masculine"),
    ("sel", "le sel", "salt", "masculine"),
    ("riz", "le riz", "rice", "masculine"),
    ("poisson", "le poisson", "fish", "masculine"),
    ("viande", "la viande", "meat", "feminine"),
    ("glace", "la glace", "ice cream", "feminine"),
]


class Server:
    """Canned responses keyed by schema name; records what was asked."""

    WORDS = [
        "matin",
        "soir",
        "midi",
        "lundi",
        "mardi",
        "jeudi",
        "samedi",
        "dimanche",
        "hiver",
        "printemps",
        "automne",
        "été",
        "toujours",
        "souvent",
        "parfois",
        "jamais",
    ]

    def __init__(self):
        self.counter = 0
        self.fib_calls = 0
        self.validation_calls = 0
        self.vocab_calls = 0
        self.vocab_counter = 0
        self.names = []

    def vocab(self, i):
        lemma, disp, en, g = FR_NOUNS[i % len(FR_NOUNS)]
        return {
            "lemma": lemma,
            "display_form": disp,
            "english": en,
            "part_of_speech": "noun",
            "gender": g,
            "plural": "",
            "example_sentence": f"Voici {disp}.",
            "example_translation": f"Here is the {en}.",
        }

    def __call__(self, kw):
        sch = schema_of(kw)
        name = sch["name"]
        self.names.append(name)
        if "Curriculum" in name:
            n = n_items(sch, "lessons")
            per = sch["schema"]["$defs"][
                next(k for k in sch["schema"]["$defs"] if "LessonPlan" in k)
            ]["properties"]["vocabulary"]["minItems"]
            return {
                "lessons": [
                    {
                        "lesson_number": k + 1,
                        "title": f"Lesson {k + 1}",
                        "scenario": "At a café.",
                        "grammar_focus": "articles",
                        "vocabulary": [self.vocab(k * per + j) for j in range(per)],
                    }
                    for k in range(n)
                ]
            }
        n = (
            n_items(sch, "items")
            if "items" in sch["schema"]["properties"]
            else n_items(sch, "verdicts")
        )
        if "VocabBatch" in name:
            self.vocab_calls += 1
            self.vocab_counter += n
            return {
                "items": [
                    self.vocab(len(FR_NOUNS) - self.vocab_counter + i) for i in range(n)
                ]
            }
        if "VerdictBatch" in name:
            self.validation_calls += 1
            return {
                "verdicts": [
                    {
                        "index": i + 1,
                        "issues": [],
                        "score": 8,
                        "acceptable": True,
                        "unambiguous": True,
                    }
                    for i in range(n)
                ]
            }
        self.counter += n
        base = self.counter * 3
        W = lambda k: self.WORDS[(base + k) % len(self.WORDS)] + str(base + k)
        if name.startswith("ConversationItemBatch"):
            return {
                "items": [
                    {
                        "lesson_number": 1,
                        "grammar_note": "vouloir",
                        "vocabulary_used": ["café"],
                        "summary": f"Ordering drinks {i}.",
                        "turns": [
                            {
                                "speaker": s,
                                "message": f"{W(i * 7 + t)} {W(i * 7 + t + 20)} bonjour",
                                "english": f"Line {t}",
                            }
                            for t, s in enumerate(["Marie", "Paul", "Marie", "Paul"])
                        ],
                    }
                    for i in range(n)
                ]
            }
        if name.startswith("TranslationItemBatch"):
            return {
                "items": [
                    {
                        "lesson_number": 1,
                        "grammar_note": "x",
                        "vocabulary_used": ["café", "serveur"],
                        "english": f"English {i}",
                        "target": f"Le serveur arrive {W(i)} {W(i + 40)}.",
                    }
                    for i in range(n)
                ]
            }
        if name.startswith("FillInBlankItemBatch"):
            self.fib_calls += 1
            bad = (
                self.fib_calls == 1
            )  # first attempt: distractor equals answer (accent-insensitive)
            return {
                "items": [
                    {
                        "lesson_number": 1,
                        "grammar_note": "x",
                        "vocabulary_used": ["café"],
                        "full_sentence": f"Je bois un café {W(i)} {W(i + 30)}.",
                        "answer": "café",
                        "distractor_1": "Cafe" if bad else "pain",
                        "distractor_2": "fromage",
                        "translation": "I drink a coffee in the morning.",
                        "explanation": "drink",
                        "why_wrong_1": "bread",
                        "why_wrong_2": "cheese",
                    }
                    for i in range(n)
                ]
            }
        raise AssertionError(f"unexpected schema {name}")


@pytest.fixture
def settings():
    s = PipelineSettings()
    s.lessons_per_unit = 2
    s.vocab_per_lesson = 6
    s.batch_sizes = {
        "vocabulary": 2,
        "conversations": 2,
        "translations": 2,
        "fill_in_blank": 2,
    }
    return s


def run_unit(
    tmp_path,
    settings,
    server=None,
    types=("pairs", "conversations", "translations", "fill_in_blank"),
):
    server = server or Server()
    client = make_client(server)
    store = ContentStore(str(tmp_path / "t.db"))
    pipe = UnitPipeline(
        client,
        client,
        settings,
        "French",
        "beginner",
        "Food, drinks, and restaurants",
        store=store,
        stats=Stats(),
        log=lambda m: None,
    )
    failures = pipe.run(list(types))
    return pipe, store, server, failures


def test_full_unit_writes_everything(tmp_path, settings):
    pipe, store, server, failures = run_unit(tmp_path, settings)
    assert failures == []
    con = sqlite3.connect(tmp_path / "t.db")
    rows = con.execute(
        "SELECT exercise_type, lesson_id, lesson_order, has_been_validated, quality_score FROM exercises_info ORDER BY id"
    ).fetchall()
    types = sorted({r[0] for r in rows})
    assert types == ["conversation", "fill_in_blank", "pairs", "translation"]
    assert len(rows) == 8  # 2 lessons x 4 types
    lid = make_lesson_id("French", "beginner", "Food, drinks, and restaurants", 1)
    assert lid == "fr-beginner-food-drinks-and-restaurants-L01"
    assert {r[1] for r in rows} == {lid, lid[:-1] + "2"}
    assert all(r[3] == 1 for r in rows)  # bug 6: has_been_validated set
    # Difficulty stored capitalised (the app filters on it)
    assert con.execute("SELECT difficulty_level FROM difficulties").fetchall() == [
        ("Beginner",)
    ]
    # Pairs come from vocabulary, with articles, linked to vocabulary rows
    pairs = con.execute(
        "SELECT language_1_content, language_2_content, vocabulary_id FROM pair_exercises"
    ).fetchall()
    assert (
        len(pairs) == 12
        and all(p[2] for p in pairs)
        and ("coffee", "le café", 1) in pairs
    )
    # Fill-in-blank: blank computed in code, explanation columns filled
    fib = con.execute(
        "SELECT sentence, correct_answer, blank_position, explanation, why_wrong_1 FROM fill_in_blank_exercises"
    ).fetchall()
    for sentence, ans, pos, expl, w1 in fib:
        assert (
            sentence.count("_") == 1
            and sentence.split()[pos].startswith("_")
            and expl
            and w1
        )
    # Conversation per-turn English + summary
    assert (
        con.execute(
            "SELECT COUNT(*) FROM conversation_exercises WHERE english_translation IS NOT NULL"
        ).fetchone()[0]
        == 8
    )
    assert con.execute("SELECT COUNT(*) FROM conversation_summaries").fetchone()[0] == 2
    # exercise <-> vocabulary links for generated exercises
    assert con.execute("SELECT COUNT(*) FROM exercise_vocabulary").fetchone()[0] > 12
    assert con.execute("SELECT COUNT(*) FROM lessons").fetchone()[0] == 2


def test_fill_in_blank_repaired_after_check_failure(tmp_path, settings):
    pipe, store, server, failures = run_unit(
        tmp_path, settings, types=("pairs", "fill_in_blank")
    )
    assert server.fib_calls == 2  # initial + one repair
    counts = pipe.stats.as_dict()["counts"]
    assert counts["fill_in_blank.check_failures"] == 2
    assert counts["fill_in_blank.accepted_after_repair"] == 2
    repair_prompt = [
        c
        for c in pipe.gen_client.fake.calls
        if "Repair task" in c["messages"][1]["content"]
    ]
    assert (
        repair_prompt
        and "must all differ" in repair_prompt[0]["messages"][1]["content"]
    )


def test_resume_skips_done_lessons(tmp_path, settings):
    run_unit(tmp_path, settings)
    pipe, store, server, failures = run_unit(tmp_path, settings)
    # Spine reused from DB, nothing regenerated.
    assert server.names == []
    con = sqlite3.connect(tmp_path / "t.db")
    assert con.execute("SELECT COUNT(*) FROM exercises_info").fetchone()[0] == 8


def test_duplicate_items_rejected_by_similarity(tmp_path, settings):
    class DupServer(Server):
        def __call__(self, kw):
            out = super().__call__(kw)
            if schema_of(kw)["name"].startswith("TranslationItemBatch"):
                for it in out["items"]:
                    it["target"] = "Je voudrais un café."  # same sentence every time
            return out

    pipe, store, server, failures = run_unit(
        tmp_path, settings, DupServer(), types=("pairs", "translations")
    )
    counts = pipe.stats.as_dict()["counts"]
    assert counts["translations.accepted"] == 1
    assert counts["translations.similarity_failures"] >= 1
    assert failures and failures[0]["stage"] == "similarity" and failures[0]["attempts"]


def test_validation_failure_logged_with_history(tmp_path, settings):
    class StrictServer(Server):
        def __call__(self, kw):
            out = super().__call__(kw)
            if (
                schema_of(kw)["name"].startswith("ItemVerdictBatch")
                and "translation" in kw["messages"][1]["content"]
            ):
                for v in out["verdicts"]:
                    v.update(score=3, acceptable=False, issues=["wrong tense"])
            return out

    settings.repair_rounds = 1
    pipe, store, server, failures = run_unit(
        tmp_path, settings, StrictServer(), types=("pairs", "translations")
    )
    trans_fail = [f for f in failures if f["exercise_type"] == "translations"]
    assert len(trans_fail) == 2  # bug 4: every failed lesson logged, not just the first
    assert all(
        len(f["attempts"]) == 2 and f["stage"] == "validation" for f in trans_fail
    )


def test_existing_texts_groups_legacy_rows(tmp_path):
    """Bug 2: legacy per-row data is grouped per exercise for dedupe."""
    path = str(tmp_path / "legacy.db")
    with LanguageDB(path) as db:
        db.add_conversation_exercise(
            "c1",
            "French",
            "Food",
            "Beginner",
            [
                {"speaker": "A", "message": "Bonjour"},
                {"speaker": "B", "message": "Salut"},
            ],
            "Greeting",
        )
        db.add_pair_exercise_batch(
            "p1",
            "French",
            "Food",
            "Beginner",
            "English",
            "French",
            [
                {"English": "apple", "French": "pomme"},
                {"English": "bread", "French": "pain"},
            ],
        )
        db.add_fill_in_blank_exercise(
            "f1",
            "French",
            "Food",
            "Beginner",
            "Je mange une _.",
            "pomme",
            "pain",
            "eau",
            3,
            "I eat an apple.",
        )
    store = ContentStore(path)
    assert store.existing_texts("French", "beginner", "conversations") == [
        "Bonjour Salut"
    ]
    assert sorted(store.existing_texts("French", "beginner", "vocabulary")) == [
        "pain",
        "pomme",
    ]
    assert store.existing_texts("French", "beginner", "fill_in_blank") == [
        "Je mange une pomme."
    ]
    assert store.existing_texts("French", "advanced", "conversations") == []


def test_failures_to_filters_only_failed_lessons(tmp_path):
    data = {
        "failures": [
            {
                "language": "French",
                "level": "beginner",
                "topic": "Food",
                "exercise_type": "translations",
                "lesson_number": 3,
            },
            {
                "language": "French",
                "level": "beginner",
                "topic": "Food",
                "exercise_type": "translations",
                "lesson_number": 7,
            },
            {
                "language": "French",
                "level": "beginner",
                "topic": "Food",
                "exercise_type": "vocabulary",
                "lesson_number": 2,
            },
            {
                "combination": {
                    "language": "Ukrainian",
                    "level": "advanced",
                    "topic": "X",
                    "exercise_type": "pairs",
                },
                "lesson_number": 0,
            },
        ]
    }
    p = tmp_path / "f.json"
    p.write_text(json.dumps(data))
    f = generate_content.failures_to_filters(str(p))
    assert f[("French", "beginner", "Food")] == {"translations": {3, 7}, "pairs": {2}}
    assert f[("Ukrainian", "advanced", "X")] == {"pairs": None}


def test_retry_regenerates_only_failed_lessons(tmp_path, settings):
    pipe, store, server, _ = run_unit(tmp_path, settings, types=("pairs",))
    server2 = Server()
    client = make_client(server2)
    pipe2 = UnitPipeline(
        client,
        client,
        settings,
        "French",
        "beginner",
        "Food, drinks, and restaurants",
        store=store,
        log=lambda m: None,
    )
    pipe2.run(["translations"], {"translations": {2}})
    con = sqlite3.connect(tmp_path / "t.db")
    orders = [
        r[0]
        for r in con.execute(
            "SELECT lesson_order FROM exercises_info WHERE exercise_type='translation'"
        )
    ]
    assert orders == [2]


def test_split_topics():
    known = [
        "Food, drinks, and restaurants",
        "Directions and transportation",
        "Shopping and money",
    ]
    assert generate_content._split_topics(
        "Food, drinks, and restaurants,Shopping and money", known
    ) == ["Food, drinks, and restaurants", "Shopping and money"]
    assert generate_content._split_topics("A;B", known) == ["A", "B"]


def test_split_adds_indexes_to_legacy_source(tmp_path):
    src = tmp_path / "legacy.db"
    con = sqlite3.connect(src)
    for t in split_database.REQUIRED_TABLES:
        con.execute(
            f"CREATE TABLE {t} (id INTEGER PRIMARY KEY, exercise_id INTEGER, language_id INTEGER, "
            "difficulty_id INTEGER, topic_id INTEGER, exercise_type TEXT, key TEXT, value TEXT)"
        )
    con.commit()
    con.close()
    split_database.main(
        ["--source", str(src), "--out-dir", str(tmp_path / "o"), "--version", "1"]
    )
    c = sqlite3.connect(tmp_path / "o" / "content.db")
    idx = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert "idx_fill_in_blank_exercises_ex" in idx and "idx_exercises_info_combo" in idx


def test_split_database(tmp_path, settings):
    run_unit(tmp_path, settings)
    out = tmp_path / "bundle"
    split_database.main(
        ["--source", str(tmp_path / "t.db"), "--out-dir", str(out), "--version", "999"]
    )
    c = sqlite3.connect(out / "content.db")
    tables = {
        r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert {
        "exercises_info",
        "pair_exercises",
        "lessons",
        "vocabulary",
        "database_metadata",
    } <= tables
    assert "users" not in tables and "chat_details" not in tables
    assert c.execute(
        "SELECT value FROM database_metadata WHERE key='version'"
    ).fetchone() == ("999",)
    assert c.execute("SELECT COUNT(*) FROM exercises_info").fetchone()[0] == 8
    assert c.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    idx = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert {
        "idx_exercises_info_combo",
        "idx_pair_exercises_ex",
        "idx_conversation_exercises_ex",
        "idx_conversation_summaries_ex",
        "idx_translation_exercises_ex",
        "idx_fill_in_blank_exercises_ex",
    } <= idx
    assert c.execute("SELECT language, code FROM languages").fetchall() == [
        ("French", "fr")
    ]
    u = sqlite3.connect(out / "userdata_template.db")
    utables = {
        r[0] for r in u.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert utables == {
        "users",
        "user_exercise_attempts",
        "user_settings",
        "chat_details",
        "chat_histories",
        "schema_version",
    }
    assert u.execute("SELECT version FROM schema_version").fetchall() == [(1,)]
    with pytest.raises(SystemExit):
        split_database.main(["--source", str(tmp_path / "t.db"), "--out-dir", str(out)])


# --------------------------------------------------------------------------
# Vocabulary over-generation, selection and top-up
# --------------------------------------------------------------------------
import re  # noqa: E402


class VocabJudgeServer(Server):
    """Validator verdicts for vocabulary decided per display form by ``judge(form) -> verdict dict``."""

    def __init__(self, judge):
        super().__init__()
        self.judge = judge
        self.spine_sizes = []
        self.vocab_requests = []

    def __call__(self, kw):
        sch = schema_of(kw)
        name = sch["name"]
        prompt = kw["messages"][1]["content"]
        if "Curriculum" in name:
            lp = next(k for k in sch["schema"]["$defs"] if "LessonPlan" in k)
            self.spine_sizes.append(
                sch["schema"]["$defs"][lp]["properties"]["vocabulary"]["minItems"]
            )
        if "VocabBatch" in name:
            self.vocab_requests.append((n_items(sch, "items"), prompt))
        out = super().__call__(kw)
        if "VerdictBatch" in name and "vocabulary card" in prompt:
            forms = re.findall(r"^\d+\. (.+?) \(", prompt, re.M)
            out["verdicts"] = [
                dict(
                    {"index": i + 1, "issues": [], "score": 8, "acceptable": True},
                    **self.judge(f),
                )
                for i, f in enumerate(forms)
            ]
        return out


def test_spine_overgenerates_and_keeps_best(tmp_path, settings):
    settings.vocab_overgenerate = 2
    rejected = {
        "le pain",
        "le lait",
    }  # one per lesson (lesson 1: words 0-7, lesson 2: 8-15)
    low = {"le café", "le verre"}

    def judge(form):
        if form in rejected:
            return {"score": 3, "acceptable": False, "issues": ["wrong gloss"]}
        return {"score": 7 if form in low else 9}

    server = VocabJudgeServer(judge)
    pipe, store, server, failures = run_unit(
        tmp_path, settings, server, types=("pairs",)
    )
    assert server.spine_sizes == [8]  # vocab_per_lesson 6 + 2
    assert (
        failures == [] and server.vocab_requests == []
    )  # surplus rejections are not repaired
    counts = pipe.stats.as_dict()["counts"]
    assert (
        counts["vocabulary.surplus_dropped"] == 2
        and counts["vocabulary.surplus_unused"] == 2
    )
    con = sqlite3.connect(tmp_path / "t.db")
    by_lesson = {}
    for lid, form in con.execute(
        "SELECT lesson_id, display_form FROM vocabulary ORDER BY id"
    ):
        by_lesson.setdefault(lid, []).append(form)
    assert [len(v) for v in by_lesson.values()] == [6, 6]
    stored = {f for v in by_lesson.values() for f in v}
    assert not (stored & rejected) and not (
        stored & low
    )  # best 6 of the 7 accepted, lowest score dropped
    # pairs == the stored lesson vocabulary, row for row
    pairs = {r[0] for r in con.execute("SELECT language_2_content FROM pair_exercises")}
    assert (
        pairs == stored
        and con.execute("SELECT COUNT(*) FROM pair_exercises").fetchone()[0] == 12
    )


def test_thin_lesson_after_repair_is_topped_up(tmp_path, settings):
    settings.vocab_overgenerate = 0
    settings.repair_rounds = 0
    bad = {"le café", "le thé", "le pain"}  # lesson 1 keeps only 3 of 6 words

    server = VocabJudgeServer(
        lambda f: (
            {"score": 2, "acceptable": False, "issues": ["bad"]} if f in bad else {}
        )
    )
    pipe, store, server, failures = run_unit(
        tmp_path, settings, server, types=("pairs",)
    )
    assert [n for n, _ in server.vocab_requests] == [
        3
    ] and "Lesson 1" in server.vocab_requests[0][1]
    assert failures == []  # the lesson was filled, its rejected words are not reported
    con = sqlite3.connect(tmp_path / "t.db")
    counts = dict(
        con.execute("SELECT lesson_id, COUNT(*) FROM vocabulary GROUP BY lesson_id")
    )
    assert sorted(counts.values()) == [6, 6]
    assert (
        con.execute(
            "SELECT COUNT(*) FROM exercises_info WHERE exercise_type='pairs'"
        ).fetchone()[0]
        == 2
    )


def test_stored_thin_lesson_topped_up_not_regenerated(tmp_path, settings):
    """Retry path: a stored lesson with < min_pairs words keeps its title, situation and
    words (exercises may already use them) and only gets the missing words."""
    store = ContentStore(str(tmp_path / "t.db"))
    s = Server()
    words = lambda idx: [dict(s.vocab(i)) for i in idx]
    store.save_lessons(
        "French",
        "beginner",
        "Food, drinks, and restaurants",
        [
            {
                "lesson_number": 1,
                "title": "Old title",
                "scenario": "Old.",
                "grammar_focus": "g",
                "vocabulary": words(range(0, 3)),
            },
            {
                "lesson_number": 2,
                "title": "L2",
                "scenario": "S2.",
                "grammar_focus": "g",
                "vocabulary": words(range(3, 9)),
            },
        ],
    )
    store.close()
    settings.vocab_overgenerate = 2
    server = VocabJudgeServer(lambda f: {})
    pipe, store, server, failures = run_unit(
        tmp_path, settings, server, types=("pairs",)
    )
    assert server.spine_sizes == []  # no curriculum call
    assert [n for n, _ in server.vocab_requests] == [5]  # 3 missing + 2 extra
    assert failures == []
    con = sqlite3.connect(tmp_path / "t.db")
    assert con.execute(
        "SELECT title, scenario FROM lessons WHERE lesson_order=1"
    ).fetchone() == ("Old title", "Old.")
    rows = con.execute(
        "SELECT lesson_id, display_form FROM vocabulary ORDER BY id"
    ).fetchall()
    l1 = [f for lid, f in rows if lid.endswith("L01")]
    assert (
        len(l1) == 6
        and l1[:3] == ["le café", "le thé", "le pain"]
        and len(set(l1)) == 6
    )
    assert len(rows) == 12  # nothing duplicated
    pair_rows = con.execute(
        "SELECT p.language_2_content FROM pair_exercises p JOIN exercises_info e ON p.exercise_id=e.id "
        "WHERE e.lesson_order=1"
    ).fetchall()
    assert sorted(r[0] for r in pair_rows) == sorted(l1)
    # a second run changes nothing
    pipe, store, server, failures = run_unit(
        tmp_path, settings, VocabJudgeServer(lambda f: {}), types=("pairs",)
    )
    assert server.names == []


def test_stress_only_rejection_is_forgiven(tmp_path, settings):
    settings.vocab_overgenerate = 0
    server = VocabJudgeServer(
        lambda f: (
            {
                "score": 5,
                "acceptable": False,
                "issues": ["The stress mark is on the wrong vowel."],
            }
            if f == "le café"
            else {}
        )
    )
    pipe, store, server, failures = run_unit(
        tmp_path, settings, server, types=("pairs",)
    )
    assert failures == [] and server.vocab_requests == []
    assert (
        pipe.stats.as_dict()["counts"]["vocabulary.accepted_despite_stress_note"] == 1
    )


def test_same_failure_twice_gets_fresh_item(tmp_path, settings):
    class Stubborn(Server):
        calls = 0

        def __call__(self, kw):
            out = super().__call__(kw)
            if schema_of(kw)["name"].startswith("TranslationItemBatch"):
                self.calls += 1
                if self.calls == 1 or "Repair task" in kw["messages"][1]["content"]:
                    for it in out["items"]:
                        it["target"] = it["english"]  # same check failure every time
            return out

    settings.repair_rounds = 2
    pipe, store, server, failures = run_unit(
        tmp_path, settings, Stubborn(), types=("pairs", "translations")
    )
    counts = pipe.stats.as_dict()["counts"]
    # round 1 repairs, round 2 sees the same issue again -> fresh generation (no "Repair task")
    assert server.calls == 3
    assert counts["translations.fresh_regenerations"] == 2
    assert counts["translations.accepted"] == 2 and failures == []
