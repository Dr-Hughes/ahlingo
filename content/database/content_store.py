# -*- coding: utf-8 -*-
"""
Single-connection, thread-safe content store used by the generation pipeline.

* One SQLite connection for the whole run (schema created/migrated once via
  ``LanguageDB``), WAL journal mode, and a lock so worker threads never write
  concurrently: effectively a single DB writer.
* One transaction per accepted batch (not one commit per row).
* Writes the curriculum extras (lessons, vocabulary, exercise_vocabulary,
  grammar notes, per-turn translations, fill-in-blank explanations, Ukrainian
  stress/transliteration) alongside the columns the app already reads.
"""

import re
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from database.database_manager import LanguageDB

# Generation-config exercise type -> value stored in exercises_info.exercise_type
STORED_TYPE = {
    "conversations": "conversation",
    "pairs": "pairs",
    "translations": "translation",
    "fill_in_blank": "fill_in_blank",
}
# BCP-47 codes for generated languages (stored in languages.code and used in lesson_id).
# Add an entry when adding a language; unknown languages get a NULL code.
LANGUAGE_CODES = {
    "French": "fr",
    "Ukrainian": "uk",
    "Spanish": "es",
    "German": "de",
    "Italian": "it",
    "Portuguese": "pt",
}


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def make_lesson_id(language: str, level: str, topic: str, lesson_number: int) -> str:
    """Stable, meaningful lesson id, e.g. 'fr-beginner-food-drinks-and-restaurants-L03'."""
    code = LANGUAGE_CODES.get(language, slugify(language))
    return f"{code}-{level.lower()}-{slugify(topic)}-L{lesson_number:02d}"


class ContentStore:
    def __init__(self, db_path: str):
        self.db_path = db_path
        self._db = LanguageDB(db_path, check_same_thread=False)
        self.conn = self._db.conn
        # Autocommit mode: transactions are explicit (BEGIN/COMMIT per batch).
        self.conn.isolation_level = None
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.lock = threading.RLock()
        self._ids: Dict[Tuple[str, str], int] = {}

    def close(self):
        with self.lock:
            self.conn.close()

    @contextmanager
    def transaction(self):
        with self.lock:
            try:
                self.conn.execute("BEGIN")
                yield self.conn
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise

    # ---------------------------------------------------------------- lookups
    def _lookup_id(self, table: str, column: str, value: str) -> int:
        key = (table, value)
        if key in self._ids:
            return self._ids[key]
        row = self.conn.execute(
            f"SELECT id FROM {table} WHERE {column} = ?", (value,)
        ).fetchone()
        if row:
            self._ids[key] = row[0]
        else:
            cur = self.conn.execute(
                f"INSERT INTO {table} ({column}) VALUES (?)", (value,)
            )
            self._ids[key] = cur.lastrowid
        return self._ids[key]

    def unit_ids(self, language: str, level: str, topic: str) -> Tuple[int, int, int]:
        with self.lock:
            lang_id = self._lookup_id("languages", "language", language)
            code = LANGUAGE_CODES.get(language)
            if code and ("code", lang_id) not in self._ids:
                self.conn.execute(
                    "UPDATE languages SET code = ? WHERE id = ? AND code IS NULL",
                    (code, lang_id),
                )
                self._ids[("code", lang_id)] = 1
            return (
                lang_id,
                self._lookup_id("difficulties", "difficulty_level", level.capitalize()),
                self._lookup_id("topics", "topic", topic),
            )

    # ---------------------------------------------------------------- reads
    def load_lessons(self, language: str, level: str, topic: str) -> List[Dict]:
        """Lessons (with their vocabulary) already stored for a unit."""
        lang_id, diff_id, topic_id = self.unit_ids(language, level, topic)
        with self.lock:
            lessons = [
                dict(r)
                for r in self.conn.execute(
                    "SELECT * FROM lessons WHERE language_id=? AND difficulty_id=? "
                    "AND topic_id=? ORDER BY lesson_order",
                    (lang_id, diff_id, topic_id),
                )
            ]
            for lesson in lessons:
                lesson["lesson_number"] = lesson["lesson_order"]
                lesson["vocabulary"] = [
                    dict(r)
                    for r in self.conn.execute(
                        "SELECT * FROM vocabulary WHERE lesson_id=? ORDER BY id",
                        (lesson["lesson_id"],),
                    )
                ]
        return lessons

    def done_lessons(
        self, language: str, level: str, topic: str, exercise_type: str
    ) -> Set[int]:
        """Lesson numbers that already have an exercise of this type (for resume)."""
        lang_id, diff_id, topic_id = self.unit_ids(language, level, topic)
        with self.lock:
            rows = self.conn.execute(
                "SELECT DISTINCT lesson_order FROM exercises_info WHERE language_id=? "
                "AND difficulty_id=? AND topic_id=? AND exercise_type=? "
                "AND lesson_order IS NOT NULL",
                (lang_id, diff_id, topic_id, STORED_TYPE[exercise_type]),
            ).fetchall()
        return {r[0] for r in rows}

    def existing_texts(
        self,
        language: str,
        level: str,
        exercise_type: str,
        topic: Optional[str] = None,
    ) -> List[str]:
        """Target-language text of existing items, for dedupe (prompt + similarity).

        Works for both legacy rows and new rows. ``exercise_type`` may be
        "vocabulary" (vocabulary table + legacy pair rows).
        """
        params: List = [language, level.capitalize()]
        topic_sql = ""
        if topic:
            topic_sql = " AND t.topic = ?"
            params.append(topic)
        base = (
            " JOIN exercises_info e ON x.exercise_id = e.id"
            " JOIN languages l ON e.language_id = l.id"
            " JOIN difficulties d ON e.difficulty_id = d.id"
            " JOIN topics t ON e.topic_id = t.id"
            " WHERE l.language = ? AND d.difficulty_level = ?" + topic_sql
        )
        with self.lock:
            if exercise_type == "translations":
                q = "SELECT x.language_2_content FROM translation_exercises x" + base
                return [r[0] for r in self.conn.execute(q, params)]
            if exercise_type == "fill_in_blank":
                q = (
                    "SELECT x.sentence, x.correct_answer FROM fill_in_blank_exercises x"
                    + base
                )
                return [s.replace("_", a, 1) for s, a in self.conn.execute(q, params)]
            if exercise_type == "conversations":
                q = (
                    "SELECT x.exercise_id, group_concat(x.message, ' ') FROM "
                    "(SELECT * FROM conversation_exercises ORDER BY conversation_order) x"
                    + base
                    + " GROUP BY x.exercise_id"
                )
                return [r[1] for r in self.conn.execute(q, params)]
            if exercise_type in ("vocabulary", "pairs"):
                q = "SELECT DISTINCT x.language_2_content FROM pair_exercises x" + base
                out = [r[0] for r in self.conn.execute(q, params)]
                vq = (
                    "SELECT v.display_form FROM vocabulary v"
                    " JOIN languages l ON v.language_id = l.id"
                    " JOIN difficulties d ON v.difficulty_id = d.id"
                    " JOIN topics t ON v.topic_id = t.id"
                    " WHERE l.language = ? AND d.difficulty_level = ?" + topic_sql
                )
                out += [r[0] for r in self.conn.execute(vq, params)]
                return list(dict.fromkeys(out))
        raise ValueError(exercise_type)

    # ---------------------------------------------------------------- writes
    def save_lessons(
        self, language: str, level: str, topic: str, lessons: Sequence[Dict]
    ) -> Dict[str, int]:
        """Upsert lessons and their accepted vocabulary. Returns {lemma: vocabulary_id}."""
        lang_id, diff_id, topic_id = self.unit_ids(language, level, topic)
        vocab_ids: Dict[str, int] = {}
        with self.transaction() as conn:
            for lesson in lessons:
                lid = make_lesson_id(language, level, topic, lesson["lesson_number"])
                conn.execute(
                    "INSERT INTO lessons (lesson_id, language_id, difficulty_id, topic_id, "
                    "lesson_order, title, scenario, grammar_focus) VALUES (?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(lesson_id) DO UPDATE SET title=excluded.title, "
                    "scenario=excluded.scenario, grammar_focus=excluded.grammar_focus",
                    (
                        lid,
                        lang_id,
                        diff_id,
                        topic_id,
                        lesson["lesson_number"],
                        lesson.get("title"),
                        lesson.get("scenario"),
                        lesson.get("grammar_focus"),
                    ),
                )
                for v in lesson.get("vocabulary", []):
                    cur = conn.execute(
                        "INSERT OR IGNORE INTO vocabulary (language_id, difficulty_id, topic_id, "
                        "lesson_id, lemma, display_form, english, part_of_speech, gender, plural, "
                        "stressed, transliteration, case_government, example_sentence, "
                        "example_translation, quality_score, dict_source, dict_verified, ipa) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            lang_id,
                            diff_id,
                            topic_id,
                            lid,
                            v["lemma"],
                            v["display_form"],
                            v["english"],
                            v.get("part_of_speech"),
                            (
                                None
                                if v.get("gender") in (None, "none")
                                else v.get("gender")
                            ),
                            v.get("plural") or None,
                            v.get("stressed") or None,
                            v.get("transliteration") or None,
                            v.get("case_government") or None,
                            v.get("example_sentence"),
                            v.get("example_translation"),
                            v.get("_score"),
                            v.get("_dict_source", v.get("dict_source")),
                            v.get("_dict_verified", v.get("dict_verified")),
                            v.get("_ipa", v.get("ipa")),
                        ),
                    )
                    if cur.rowcount:
                        vocab_ids[v["lemma"]] = cur.lastrowid
                    else:
                        row = conn.execute(
                            "SELECT id FROM vocabulary WHERE language_id=? AND difficulty_id=? "
                            "AND topic_id=? AND lemma=? AND part_of_speech IS ?",
                            (
                                lang_id,
                                diff_id,
                                topic_id,
                                v["lemma"],
                                v.get("part_of_speech"),
                            ),
                        ).fetchone()
                        if row:
                            vocab_ids[v["lemma"]] = row[0]
        return vocab_ids

    def _vocab_lookup(self, conn, lesson_id: str) -> Dict[str, int]:
        out = {}
        for vid, lemma, display in conn.execute(
            "SELECT id, lemma, display_form FROM vocabulary WHERE lesson_id=?",
            (lesson_id,),
        ):
            out[lemma.lower()] = vid
            out[display.lower()] = vid
        return out

    def _insert_info(
        self,
        conn,
        unit_ids,
        language,
        level,
        topic,
        exercise_type,
        lesson_number,
        grammar_note,
        score,
    ) -> int:
        lang_id, diff_id, topic_id = unit_ids
        lid = make_lesson_id(language, level, topic, lesson_number)
        name = f"{lid}-{STORED_TYPE[exercise_type]}-{uuid.uuid4().hex[:8]}"
        cur = conn.execute(
            "INSERT INTO exercises_info (exercise_name, topic_id, difficulty_id, language_id, "
            "exercise_type, lesson_id, has_been_validated, lesson_order, grammar_note, quality_score) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                name,
                topic_id,
                diff_id,
                lang_id,
                STORED_TYPE[exercise_type],
                lid,
                1 if score is not None else 0,
                lesson_number,
                grammar_note,
                score,
            ),
        )
        return cur.lastrowid

    def save_exercises(
        self,
        language: str,
        level: str,
        topic: str,
        exercise_type: str,
        accepted: Sequence[Dict],
    ) -> List[int]:
        """Insert a batch of accepted exercises in ONE transaction.

        Each entry: {"lesson_number", "item" (generator dict), "row" (DB-shaped
        dict for fill_in_blank), "score" (validator score or None)}. Pairs
        entries carry "vocabulary": [vocab dicts with "id"].
        """
        unit = self.unit_ids(language, level, topic)
        ids = []
        with self.transaction() as conn:
            for entry in accepted:
                n = entry["lesson_number"]
                item = entry.get("item", {})
                score = entry.get("score")
                ex_id = self._insert_info(
                    conn,
                    unit,
                    language,
                    level,
                    topic,
                    exercise_type,
                    n,
                    item.get("grammar_note"),
                    score,
                )
                ids.append(ex_id)
                linked: Set[int] = set()
                if exercise_type == "conversations":
                    for order, turn in enumerate(item["turns"]):
                        conn.execute(
                            "INSERT INTO conversation_exercises (exercise_id, conversation_order, "
                            "speaker, message, english_translation) VALUES (?,?,?,?,?)",
                            (
                                ex_id,
                                order,
                                turn["speaker"],
                                turn["message"],
                                turn.get("english"),
                            ),
                        )
                    conn.execute(
                        "INSERT INTO conversation_summaries (exercise_id, summary) VALUES (?,?)",
                        (ex_id, item["summary"]),
                    )
                elif exercise_type == "translations":
                    conn.execute(
                        "INSERT INTO translation_exercises (exercise_id, language_1, language_2, "
                        "language_1_content, language_2_content) VALUES (?,?,?,?,?)",
                        (ex_id, "English", language, item["english"], item["target"]),
                    )
                elif exercise_type == "fill_in_blank":
                    row = entry["row"]
                    conn.execute(
                        "INSERT INTO fill_in_blank_exercises (exercise_id, sentence, correct_answer, "
                        "incorrect_1, incorrect_2, blank_position, translation, explanation, "
                        "why_wrong_1, why_wrong_2) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (
                            ex_id,
                            row["sentence"],
                            row["correct_answer"],
                            row["incorrect_1"],
                            row["incorrect_2"],
                            row["blank_position"],
                            row["translation"],
                            row.get("explanation"),
                            row.get("why_wrong_1"),
                            row.get("why_wrong_2"),
                        ),
                    )
                elif exercise_type == "pairs":
                    for v in entry["vocabulary"]:
                        conn.execute(
                            "INSERT INTO pair_exercises (exercise_id, language_1, language_2, "
                            "language_1_content, language_2_content, language_2_stressed, "
                            "language_2_transliteration, vocabulary_id) VALUES (?,?,?,?,?,?,?,?)",
                            (
                                ex_id,
                                "English",
                                language,
                                v["english"],
                                v["display_form"],
                                v.get("stressed") or None,
                                v.get("transliteration") or None,
                                v.get("id"),
                            ),
                        )
                        if v.get("id"):
                            linked.add(v["id"])
                else:
                    raise ValueError(exercise_type)

                if exercise_type != "pairs":
                    lookup = self._vocab_lookup(
                        conn, make_lesson_id(language, level, topic, n)
                    )
                    for lemma in item.get("vocabulary_used") or []:
                        vid = lookup.get(str(lemma).lower().strip())
                        if vid:
                            linked.add(vid)
                for vid in linked:
                    conn.execute(
                        "INSERT OR IGNORE INTO exercise_vocabulary (exercise_id, vocabulary_id) VALUES (?,?)",
                        (ex_id, vid),
                    )
        return ids

    def set_version(self, version: int):
        with self.transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO database_metadata (key, value) VALUES ('version', ?)",
                (str(version),),
            )
