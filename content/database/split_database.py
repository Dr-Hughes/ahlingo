#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Split a generated database into the two files the mobile app bundles:

* ``content.db`` -- read-only content (exercises, lessons, vocabulary, lookup
  tables, metadata incl. the ``version`` the app compares against
  ``DATABASE_CONFIG.CONTENT_DB.VERSION``).
* ``userdata_template.db`` -- the empty user schema (users, attempts,
  settings, chat tables, ``schema_version`` = 1), identical to the template the
  app currently ships.

The table set and DDL mirror ahlingo_mobile/assets/databases/*.db. New
curriculum tables (lessons, vocabulary, exercise_vocabulary) and the added
nullable columns are carried over; the app ignores what it does not query.

Usage (from the repo root):
    python content/database/split_database.py \\
        --source database/languageLearningDatabase_v2.db \\
        --out-dir /tmp/ahlingo_bundle --version 161

This script does not bump the app's version constant: do that by hand in
ahlingo_mobile/src/utils/constants.ts when shipping.
"""

import argparse
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

CONTENT_TABLES = [
    "database_metadata",
    "pronunciation_audio",
    "difficulties",
    "languages",
    "topics",
    "exercises_info",
    "pair_exercises",
    "conversation_exercises",
    "conversation_summaries",
    "translation_exercises",
    "fill_in_blank_exercises",
    # curriculum extras (optional in the source)
    "lessons",
    "vocabulary",
    "exercise_vocabulary",
]
REQUIRED_TABLES = CONTENT_TABLES[:11]

# The app joins on these constantly; always created in content.db (even when
# the source DB predates them).
CONTENT_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_exercises_info_combo ON exercises_info (language_id, difficulty_id, topic_id, exercise_type)",
    "CREATE INDEX IF NOT EXISTS idx_pair_exercises_ex ON pair_exercises (exercise_id)",
    "CREATE INDEX IF NOT EXISTS idx_conversation_exercises_ex ON conversation_exercises (exercise_id)",
    "CREATE INDEX IF NOT EXISTS idx_conversation_summaries_ex ON conversation_summaries (exercise_id)",
    "CREATE INDEX IF NOT EXISTS idx_translation_exercises_ex ON translation_exercises (exercise_id)",
    "CREATE INDEX IF NOT EXISTS idx_fill_in_blank_exercises_ex ON fill_in_blank_exercises (exercise_id)",
]

USERDATA_DDL = [
    """CREATE TABLE users (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                last_login TIMESTAMP
            )""",
    """CREATE TABLE user_exercise_attempts (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL,
                exercise_id INTEGER NOT NULL,
                is_correct BOOLEAN NOT NULL,
                attempt_date TIMESTAMP NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users (id),
                FOREIGN KEY (exercise_id) REFERENCES exercises_info (id)
            )""",
    """CREATE TABLE user_settings (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL,
                setting_name TEXT NOT NULL,
                setting_value TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users (id),
                UNIQUE(user_id, setting_name)
            )""",
    """CREATE TABLE chat_details (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL,
                language TEXT NOT NULL,
                difficulty TEXT NOT NULL,
                model TEXT NOT NULL,
                created_at TIMESTAMP NOT NULL,
                last_updated TIMESTAMP NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users (id)
            )""",
    """CREATE TABLE chat_histories (
                id INTEGER PRIMARY KEY,
                chat_id INTEGER NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                timestamp TIMESTAMP NOT NULL,
                FOREIGN KEY (chat_id) REFERENCES chat_details (id)
            )""",
    """CREATE TABLE schema_version (
          version INTEGER PRIMARY KEY,
          applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""",
]


def build_content_db(source: Path, dest: Path, version: int = None) -> int:
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    present = {
        r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    missing = [t for t in REQUIRED_TABLES if t not in present]
    if missing:
        raise SystemExit(f"Source DB is missing required tables: {missing}")
    if version is None:
        row = src.execute(
            "SELECT value FROM database_metadata WHERE key='version'"
        ).fetchone()
        if not row:
            raise SystemExit(
                "No --version given and the source has no database_metadata version"
            )
        version = int(row[0])
    tables = [t for t in CONTENT_TABLES if t in present]
    ddl = {
        name: sql
        for name, sql in src.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' AND sql IS NOT NULL"
        )
    }
    indexes = [
        sql
        for (tbl, sql) in src.execute(
            "SELECT tbl_name, sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"
        )
        if tbl in tables
    ]
    src.close()

    # URI-enabled connection so the source can be attached read-only.
    out = sqlite3.connect(f"file:{dest}", uri=True)
    out.execute("PRAGMA journal_mode=DELETE")
    for t in tables:
        out.execute(ddl[t])
    out.execute("ATTACH DATABASE ? AS src", (f"file:{source}?mode=ro",))
    with out:
        for t in tables:
            cols = [r[1] for r in out.execute(f"PRAGMA main.table_info({t})")]
            col_list = ", ".join(cols)
            out.execute(
                f"INSERT INTO main.{t} ({col_list}) SELECT {col_list} FROM src.{t}"
            )
        out.execute(
            "INSERT OR REPLACE INTO main.database_metadata (key, value) VALUES ('version', ?)",
            (str(version),),
        )
        for sql in indexes:
            out.execute(
                sql.replace("CREATE INDEX ", "CREATE INDEX IF NOT EXISTS ", 1)
                if "IF NOT EXISTS" not in sql
                else sql
            )
        for sql in CONTENT_INDEXES:
            out.execute(sql)
    out.execute("DETACH DATABASE src")
    out.execute("VACUUM")
    out.close()
    return version


def build_userdata_template(dest: Path):
    out = sqlite3.connect(dest)
    out.execute("PRAGMA journal_mode=DELETE")
    with out:
        for ddl in USERDATA_DDL:
            out.execute(ddl)
        out.execute(
            "INSERT INTO schema_version (version, applied_at) VALUES (1, ?)",
            (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),),
        )
    out.execute("VACUUM")
    out.close()


def main(argv=None):
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--source", required=True, help="Generated database to split")
    p.add_argument(
        "--out-dir",
        required=True,
        help="Directory to write content.db and userdata_template.db",
    )
    p.add_argument(
        "--version", type=int, help="Content version to stamp (default: the source's)"
    )
    p.add_argument(
        "--overwrite", action="store_true", help="Replace existing output files"
    )
    args = p.parse_args(argv)

    source = Path(args.source).resolve()
    if not source.exists():
        raise SystemExit(f"Source not found: {source}")
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    content, userdata = out_dir / "content.db", out_dir / "userdata_template.db"
    for f in (content, userdata):
        if f.exists():
            if not args.overwrite:
                raise SystemExit(f"{f} exists; pass --overwrite to replace it")
            f.unlink()

    version = build_content_db(source, content, args.version)
    build_userdata_template(userdata)
    con = sqlite3.connect(content)
    n = con.execute("SELECT COUNT(*) FROM exercises_info").fetchone()[0]
    con.close()
    print(f"Wrote {content} (version {version}, {n} exercises) and {userdata}")
    print(
        "Reminder: set DATABASE_CONFIG.CONTENT_DB.VERSION in "
        f"ahlingo_mobile/src/utils/constants.ts to {version} when shipping."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
