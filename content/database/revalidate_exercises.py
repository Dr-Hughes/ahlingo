# -*- coding: utf-8 -*-
"""
Re-validate exercises already stored in a generated database with the
pipeline's batched LLM validator (same prompts, schemas and verdict rules as
generation; fill-in-blank uses FillInBlankVerdict with ``unambiguous`` and
require_unambiguous on), and optionally delete the rejected ones so that a
normal generation run refills those lessons.

Default is a dry run: the verdicts are computed and written to the report, the
DB is not touched. ``--apply`` then, in ONE transaction:

* deletes every rejected exercise: its exercises_info row plus every row of any
  table with an ``exercise_id`` column (detail rows, exercise_vocabulary links,
  user attempts, ...; discovered from the schema, not hard-coded);
* stores the new score for the accepted ones (exercises_info.quality_score,
  has_been_validated = 1).

Items the validator returned no verdict for are left untouched (reported as
errors). ``--from-report`` applies the verdicts of an earlier dry run instead of
calling the LLM again.

    uv run python content/database/revalidate_exercises.py --db database/languageLearningDatabase_v2.db \
        --exercise-type fill_in_blank --languages French,Ukrainian --report logs/generation/reval_fib.json
    uv run python content/database/revalidate_exercises.py --db database/languageLearningDatabase_v2.db \
        --from-report logs/generation/reval_fib.json --apply

Afterwards regenerate the deleted lessons with generate_content.py (it only
fills lessons that have no exercise of the type). Never run --apply on a DB
that a generation run is still writing to.
"""

import argparse
import json
import sqlite3
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Sequence

CONTENT_DIR = Path(__file__).resolve().parent.parent
if str(CONTENT_DIR) not in sys.path:
    sys.path.insert(0, str(CONTENT_DIR))

from database.content_store import STORED_TYPE  # noqa: E402
from generation.core.batch_validator import validate_batch  # noqa: E402

DEFAULT_CONFIG = CONTENT_DIR / "generation/config/database_generation.json"
SUPPORTED = ("fill_in_blank", "translations", "conversations")


def _split(value: Optional[str]) -> Optional[List[str]]:
    if not value:
        return None
    return [v.strip() for v in value.split(",") if v.strip()]


# ---------------------------------------------------------------- loading
def load_items(
    conn: sqlite3.Connection,
    exercise_type: str,
    languages: Optional[Sequence[str]] = None,
    levels: Optional[Sequence[str]] = None,
    topics: Optional[Sequence[str]] = None,
) -> Dict[tuple, List[Dict]]:
    """Stored exercises of ``exercise_type`` as validator items, grouped per unit
    {(language, level, topic): [item]}; each item carries ``_id`` and ``_meta``."""
    if exercise_type not in SUPPORTED:
        raise ValueError(
            f"unsupported exercise type {exercise_type!r}; choose from {SUPPORTED}"
        )
    old_factory, conn.row_factory = conn.row_factory, sqlite3.Row
    try:
        return _load(conn, exercise_type, languages, levels, topics)
    finally:
        conn.row_factory = old_factory


def _load(conn, exercise_type, languages, levels, topics) -> Dict[tuple, List[Dict]]:
    infos = conn.execute(
        "SELECT e.id, e.lesson_id, e.lesson_order, e.quality_score, l.language, "
        "d.difficulty_level AS level, t.topic FROM exercises_info e "
        "JOIN languages l ON l.id = e.language_id JOIN difficulties d ON d.id = e.difficulty_id "
        "JOIN topics t ON t.id = e.topic_id WHERE e.exercise_type = ? ORDER BY e.id",
        (STORED_TYPE[exercise_type],),
    ).fetchall()
    want_lv = {l.lower() for l in levels} if levels else None
    units: Dict[tuple, List[Dict]] = defaultdict(list)
    for info in infos:
        if languages and info["language"] not in languages:
            continue
        if want_lv and info["level"].lower() not in want_lv:
            continue
        if topics and info["topic"] not in topics:
            continue
        item = _detail(conn, exercise_type, info["id"])
        if item is None:
            continue
        item["_id"] = info["id"]
        item["_meta"] = {
            "lesson_id": info["lesson_id"],
            "lesson_order": info["lesson_order"],
            "old_score": info["quality_score"],
        }
        units[(info["language"], info["level"], info["topic"])].append(item)
    return dict(units)


def _detail(conn, exercise_type: str, ex_id: int) -> Optional[Dict]:
    if exercise_type == "fill_in_blank":
        row = conn.execute(
            "SELECT * FROM fill_in_blank_exercises WHERE exercise_id=?", (ex_id,)
        ).fetchone()
        if row is None:
            return None
        return {
            k: row[k]
            for k in (
                "sentence",
                "correct_answer",
                "incorrect_1",
                "incorrect_2",
                "translation",
                "explanation",
                "why_wrong_1",
                "why_wrong_2",
            )
        }
    if exercise_type == "translations":
        row = conn.execute(
            "SELECT language_1_content, language_2_content FROM translation_exercises WHERE exercise_id=?",
            (ex_id,),
        ).fetchone()
        return None if row is None else {"english": row[0], "target": row[1]}
    turns = conn.execute(
        "SELECT speaker, message, english_translation FROM conversation_exercises "
        "WHERE exercise_id=? ORDER BY conversation_order",
        (ex_id,),
    ).fetchall()
    if not turns:
        return None
    summ = conn.execute(
        "SELECT summary FROM conversation_summaries WHERE exercise_id=?", (ex_id,)
    ).fetchone()
    return {
        "summary": summ[0] if summ else "",
        "turns": [
            {"speaker": t[0], "message": t[1], "english": t[2] or ""} for t in turns
        ],
    }


# ---------------------------------------------------------------- validation
def revalidate(
    client,
    exercise_type: str,
    units: Dict[tuple, List[Dict]],
    *,
    thinking: bool = True,
    batch_size: int = 10,
    threshold: int = 6,
    require_unambiguous: bool = True,
    max_tokens: Optional[int] = None,
    concurrency: int = 1,
    log=print,
) -> List[Dict]:
    """Run the batched validator over every unit; one result dict per item."""
    results: List[Dict] = []
    lock = threading.Lock()

    def one(key, items):
        language, level, topic = key
        t0 = time.time()
        verdicts = validate_batch(
            client,
            exercise_type,
            language,
            level,
            topic,
            [{k: v for k, v in it.items() if not k.startswith("_")} for it in items],
            threshold=threshold,
            require_unambiguous=require_unambiguous,
            thinking=thinking,
            batch_size=batch_size,
            max_tokens=max_tokens,
        )
        out = []
        for it, v in zip(items, verdicts):
            out.append(
                {
                    "exercise_id": it["_id"],
                    "language": language,
                    "level": level,
                    "topic": topic,
                    **it["_meta"],
                    "status": (
                        "error" if v.error else ("pass" if v.passed else "reject")
                    ),
                    "score": v.score,
                    "issues": v.issues,
                    "item": {k: val for k, val in it.items() if not k.startswith("_")},
                }
            )
        c = Counter(r["status"] for r in out)
        with lock:
            results.extend(out)
            log(
                f"  {language}/{level}/{topic}: {len(out)} checked, {c['reject']} rejected, "
                f"{c['error']} errors ({time.time() - t0:.0f}s)"
            )

    with ThreadPoolExecutor(max(1, concurrency)) as pool:
        futs = [pool.submit(one, k, v) for k, v in sorted(units.items())]
        for f in as_completed(futs):
            f.result()
    results.sort(key=lambda r: r["exercise_id"])
    return results


# ---------------------------------------------------------------- applying
def exercise_id_tables(conn: sqlite3.Connection) -> List[str]:
    """Every table (other than exercises_info) with an ``exercise_id`` column."""
    out = []
    for (name,) in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    ):
        if name == "exercises_info":
            continue
        cols = {r[1] for r in conn.execute(f'PRAGMA table_info("{name}")')}
        if "exercise_id" in cols:
            out.append(name)
    return out


def apply_results(conn: sqlite3.Connection, results: Sequence[Dict]) -> Dict[str, int]:
    """Delete rejected exercises (and everything keyed on them); store scores of
    accepted ones. One transaction. Returns rows deleted per table + updated."""
    reject = [r["exercise_id"] for r in results if r["status"] == "reject"]
    passed = [(r["score"], r["exercise_id"]) for r in results if r["status"] == "pass"]
    counts: Dict[str, int] = {}
    conn.isolation_level = None
    conn.execute("BEGIN")
    try:
        tables = exercise_id_tables(conn)
        for start in range(0, len(reject), 500):
            chunk = reject[start : start + 500]
            marks = ",".join("?" * len(chunk))
            for t in tables:
                cur = conn.execute(
                    f'DELETE FROM "{t}" WHERE exercise_id IN ({marks})', chunk
                )
                counts[t] = counts.get(t, 0) + cur.rowcount
            cur = conn.execute(
                f"DELETE FROM exercises_info WHERE id IN ({marks})", chunk
            )
            counts["exercises_info"] = counts.get("exercises_info", 0) + cur.rowcount
        conn.executemany(
            "UPDATE exercises_info SET quality_score=?, has_been_validated=1 WHERE id=?",
            passed,
        )
        counts["scores_updated"] = len(passed)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return counts


def summarize(results: Sequence[Dict]) -> Dict:
    by_cell: Dict[str, Counter] = defaultdict(Counter)
    for r in results:
        c = by_cell[f"{r['language']}/{r['level']}"]
        c["checked"] += 1
        c[r["status"]] += 1
    return {k: dict(v) for k, v in sorted(by_cell.items())}


# ---------------------------------------------------------------- CLI
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Re-validate stored exercises and drop the rejected ones"
    )
    p.add_argument("--db", required=True, help="Generated SQLite database")
    p.add_argument("--config", default=str(DEFAULT_CONFIG))
    p.add_argument("--exercise-type", default="fill_in_blank", choices=SUPPORTED)
    p.add_argument("--languages", help="Comma-separated, e.g. French,Ukrainian")
    p.add_argument("--levels", help="Comma-separated, e.g. beginner,advanced")
    p.add_argument("--topics", help="Topics separated by ';'")
    p.add_argument(
        "--thinking",
        choices=["on", "off"],
        default="on",
        help="Validator reasoning (default on)",
    )
    p.add_argument(
        "--batch-size",
        type=int,
        default=10,
        help="Items per validation call (default 10)",
    )
    p.add_argument(
        "--max-tokens", type=int, default=32768, help="Upper bound per validation call"
    )
    p.add_argument(
        "--threshold",
        type=int,
        help="Minimum score (default: config validation_threshold)",
    )
    p.add_argument(
        "--allow-ambiguous",
        action="store_true",
        help="Do not reject fill-in-blank marked ambiguous",
    )
    p.add_argument(
        "--concurrency", type=int, default=2, help="Units validated in parallel"
    )
    p.add_argument("--base-url")
    p.add_argument("--api-key")
    p.add_argument("--model")
    g = p.add_mutually_exclusive_group()
    g.add_argument(
        "--dry-run", action="store_true", default=True, help="Report only (default)"
    )
    g.add_argument(
        "--apply", action="store_true", help="Delete rejected exercises, store scores"
    )
    p.add_argument(
        "--from-report", help="Reuse the verdicts of an earlier report (no LLM calls)"
    )
    p.add_argument(
        "--report",
        help="Report JSON path (default logs/generation/revalidate_<ts>.json)",
    )
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    t0 = time.time()
    if not Path(args.db).exists():
        print(f"ERROR: no such database: {args.db}", file=sys.stderr)
        return 2
    report_path = Path(
        args.report or f"logs/generation/revalidate_{datetime.now():%Y%m%d_%H%M%S}.json"
    )

    if args.from_report:
        with open(args.from_report) as f:
            prev = json.load(f)
        results = prev["results"]
        meta = dict(prev.get("settings", {}), from_report=args.from_report)
        print(f"Using {len(results)} verdicts from {args.from_report}")
    else:
        from generation.core.llm_client import (
            LLMClient,
            LLMConfigError,
            load_llm_settings,
            settings_as_dict,
        )

        with open(args.config) as f:
            config = json.load(f)
        gs = config.get("generation_settings", {})
        threshold = (
            args.threshold
            if args.threshold is not None
            else gs.get("validation_threshold", 6)
        )
        try:
            settings = load_llm_settings(
                config,
                "validation",
                overrides={
                    "base_url": args.base_url,
                    "api_key": args.api_key,
                    "model": args.model,
                },
            )
            client = LLMClient(settings=settings)
            client.verify_model()
        except LLMConfigError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        conn = sqlite3.connect(args.db)
        units = load_items(
            conn,
            args.exercise_type,
            _split(args.languages),
            _split(args.levels),
            [t.strip() for t in args.topics.split(";")] if args.topics else None,
        )
        conn.close()
        n = sum(len(v) for v in units.values())
        print(
            f"Re-validating {n} {args.exercise_type} exercises in {len(units)} units "
            f"({settings.describe()}, thinking={args.thinking}, batch={args.batch_size})"
        )
        results = revalidate(
            client,
            args.exercise_type,
            units,
            thinking=args.thinking == "on",
            batch_size=args.batch_size,
            threshold=threshold,
            require_unambiguous=not args.allow_ambiguous,
            max_tokens=args.max_tokens,
            concurrency=args.concurrency,
        )
        meta = {
            "exercise_type": args.exercise_type,
            "thinking": args.thinking,
            "batch_size": args.batch_size,
            "threshold": threshold,
            "require_unambiguous": not args.allow_ambiguous,
            "llm": settings_as_dict(settings),
        }

    applied = None
    if args.apply:
        conn = sqlite3.connect(args.db)
        applied = apply_results(conn, results)
        conn.close()
        print(f"Applied: {applied}")
    else:
        print("Dry run: database not modified (use --apply)")

    summary = summarize(results)
    issues = Counter(i for r in results if r["status"] == "reject" for i in r["issues"])
    report = {
        "timestamp": datetime.now().isoformat(),
        "db": args.db,
        "elapsed_seconds": round(time.time() - t0, 1),
        "settings": meta,
        "applied": applied,
        "summary": summary,
        "results": results,
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with open(report_path, "w") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
    for cell, c in summary.items():
        print(
            f"  {cell:28s} checked={c.get('checked', 0)} reject={c.get('reject', 0)} error={c.get('error', 0)}"
        )
    print(
        f"  distinct rejection issues: {len(issues)}; report: {report_path} ({time.time() - t0:.0f}s)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
