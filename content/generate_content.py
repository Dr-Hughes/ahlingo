#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Curriculum-first content generation with deterministic checks, batched
validation and repair-with-feedback.

For every (language, level, topic) unit:
  1. one call designs the unit's curriculum spine: N lessons, each with a
     situation, a grammar focus and its vocabulary (pairs exercises are the
     validated vocabulary of each lesson);
  2. per exercise type, one call writes the exercises for a batch of lessons;
  3. each item passes deterministic checks -> similarity check -> batched LLM
     validation; only rejected items are regenerated, with the issues fed back;
  4. accepted items are written in one transaction per batch.

Units run concurrently in a small worker pool; one SQLite connection (WAL)
serialises the writes. Re-running the same command resumes: lessons that
already have an exercise of a given type are skipped.

Usage (from the repo root):
    python content/generate_content.py --db-path database/languageLearningDatabase_v2.db \\
        --languages French,Ukrainian
    python content/generate_content.py --languages French --levels beginner \\
        --topics "Food, drinks, and restaurants" --lessons 2 --dry-run
    python content/generate_content.py --retry-failures logs/generation/run_X.json
"""

import argparse
import json
import logging
import shutil
import sys
import tempfile
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).parent))

from tqdm import tqdm

from database.content_store import ContentStore
from generation.core.llm_client import (
    LLMClient,
    LLMConfigError,
    load_llm_settings,
    settings_as_dict,
)
from generation.core.pipeline import (
    EXERCISE_TYPES,
    PipelineSettings,
    Stats,
    UnitPipeline,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = REPO_ROOT / "content/generation/config/database_generation.json"
DEFAULT_DB = REPO_ROOT / "database/languageLearningDatabase.db"


def _split(value: Optional[str]) -> Optional[List[str]]:
    if not value:
        return None
    return [v.strip() for v in value.split(",") if v.strip()]


def _split_topics(value: Optional[str], known: List[str]) -> Optional[List[str]]:
    """Topics contain commas ("Food, drinks, and restaurants"): prefer known names, use ';' or '|' to separate."""
    if not value:
        return None
    for sep in (";", "|"):
        if sep in value:
            return [v.strip() for v in value.split(sep) if v.strip()]
    if value.strip() in known:
        return [value.strip()]
    found, rest = [], value
    for topic in sorted(known, key=len, reverse=True):
        if topic in rest:
            found.append(topic)
            rest = rest.replace(topic, "")
    leftovers = [v.strip() for v in rest.split(",") if v.strip()]
    return found + leftovers


def load_config(path: str) -> Dict[str, Any]:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Configuration file not found: {p.resolve()}")
    with open(p) as f:
        config = json.load(f)
    for key in ("languages", "levels", "topics", "exercise_types"):
        if key not in config:
            raise ValueError(f"Missing required field in config: {key}")
    if "llm" not in config and "llm_servers" not in config:
        raise ValueError("Missing 'llm' section in config")
    return config


class ContentGenerator:
    """Runs UnitPipelines over all requested units with a worker pool."""

    def __init__(
        self,
        config: Dict[str, Any],
        db_path: str,
        gen_client: LLMClient,
        val_client: LLMClient,
        settings: PipelineSettings,
        concurrency: int = 2,
        dry_run: bool = False,
        failures_dir: str = "logs/generation",
    ):
        self.config = config
        self.settings = settings
        self.gen_client = gen_client
        self.val_client = val_client
        self.concurrency = max(1, concurrency)
        self.dry_run = dry_run
        self.failures_dir = Path(failures_dir)
        self.stats = Stats()
        self.failures: List[Dict] = []
        self._lock = threading.Lock()
        self._tmpdir = None
        if dry_run:
            # Never touch the real DB in a dry run: work on a throwaway copy.
            self._tmpdir = tempfile.mkdtemp(prefix="ahlingo_dry_run_")
            tmp = Path(self._tmpdir) / "dry_run.db"
            if Path(db_path).exists():
                shutil.copy(db_path, tmp)
            print(f"[dry run] working on a temporary copy: {tmp}")
            db_path = str(tmp)
        self.db_path = db_path
        self.store = ContentStore(db_path)
        self._t0 = time.time()
        self.report_path = (
            self.failures_dir / f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        )

    def units(self, languages=None, levels=None, topics=None) -> List[Dict[str, str]]:
        return [
            {"language": lang, "level": lvl, "topic": t}
            for lang in (languages or self.config["languages"])
            for lvl in (levels or self.config["levels"])
            for t in (topics or self.config["topics"])
        ]

    def _run_unit(
        self, unit: Dict, exercise_types: List[str], lesson_filter=None
    ) -> Dict:
        t0 = time.time()
        pipe = UnitPipeline(
            self.gen_client,
            self.val_client,
            self.settings,
            unit["language"],
            unit["level"],
            unit["topic"],
            store=self.store,
            write=True,
            stats=self.stats,
            log=lambda msg: tqdm.write(msg),
        )
        try:
            failures = pipe.run(exercise_types, lesson_filter)
        except Exception as exc:  # keep the pool alive; record and move on
            logging.exception("Unit %s failed", unit)
            failures = [
                dict(
                    unit,
                    exercise_type=et,
                    stage="exception",
                    issues=[str(exc)],
                    lesson_number=None,
                )
                for et in exercise_types
            ]
        with self._lock:
            self.failures.extend(failures)
            self.save_report(
                time.time() - self._t0, quiet=True
            )  # incremental: survives crashes
        counts = {et: len(pipe.accepted.get(et, [])) for et in exercise_types}
        tqdm.write(
            f"  done {unit['language']}/{unit['level']}/{unit['topic']}: "
            + ", ".join(f"{k}={v}" for k, v in counts.items())
            + f", failures={len(failures)} ({time.time() - t0:.0f}s)"
        )
        return counts

    def run(
        self,
        units: List[Dict],
        exercise_types: List[str],
        lesson_filters: Optional[Dict] = None,
    ):
        s = self.settings
        print("=" * 78)
        print("AHLingo content generation")
        print(f"  DB:            {self.db_path}")
        print(
            f"  generation:    {self.gen_client.settings.describe()} (thinking={'on' if s.thinking_generation else 'off'})"
        )
        print(
            f"  validation:    {self.val_client.settings.describe()} (thinking={'on' if s.thinking_validation else 'off'}, enabled={s.validate})"
        )
        print(
            f"  dictionary:    {'on (' + s.dictionary.index_dir + ')' if s.dictionary.enabled else 'off'}   languagetool: {'on' if s.languagetool.enabled else 'off'}"
        )
        print(f"  units:         {len(units)}  x  types: {', '.join(exercise_types)}")
        print(
            f"  lessons/unit:  {s.lessons_per_unit}  batch sizes: {s.batch_sizes}  concurrency: {self.concurrency}"
        )
        print("=" * 78)
        t0 = time.time()
        with (
            ThreadPoolExecutor(self.concurrency) as pool,
            tqdm(total=len(units), desc="units") as bar,
        ):
            futures = []
            for u in units:
                key = (u["language"], u["level"], u["topic"])
                lf = lesson_filters.get(key) if lesson_filters else None
                futures.append(pool.submit(self._run_unit, u, exercise_types, lf))
            for fut in as_completed(futures):
                fut.result()
                bar.update(1)
        elapsed = time.time() - t0
        self.print_summary(elapsed)
        self.save_report(elapsed)

    def print_summary(self, elapsed: float):
        d = self.stats.as_dict()
        print("\n" + "=" * 78)
        print(f"GENERATION SUMMARY  ({elapsed / 60:.1f} min)")
        for k, v in d["counts"].items():
            print(f"  {k:40s} {v}")
        tot = defaultdict(float)
        for stage, vals in d["llm"].items():
            for k, v in vals.items():
                tot[k] += v
        print(
            f"  LLM calls={int(tot['calls'])} requests={int(tot['requests'])} "
            f"prompt_tokens={int(tot['prompt_tokens'])} (cached {int(tot['cached_tokens'])}) "
            f"completion_tokens={int(tot['completion_tokens'])} (reasoning {int(tot['reasoning_tokens'])}) "
            f"failed_calls={int(tot['failed_calls'])}"
        )
        print(f"  final failures: {len(self.failures)}")
        print("=" * 78)

    def save_report(self, elapsed: float, quiet: bool = False):
        """Run report incl. every failed lesson; usable with --retry-failures."""
        self.failures_dir.mkdir(parents=True, exist_ok=True)
        report = {
            "timestamp": datetime.now().isoformat(),
            "elapsed_seconds": elapsed,
            "db_path": self.db_path,
            "generation_llm": settings_as_dict(self.gen_client.settings),
            "validation_llm": settings_as_dict(self.val_client.settings),
            "settings": vars(self.settings),
            "stats": self.stats.as_dict(),
            "failures": self.failures,
        }
        tmp = self.report_path.with_suffix(".tmp")
        with open(tmp, "w") as f:
            json.dump(report, f, indent=2, ensure_ascii=False, default=str)
        tmp.replace(self.report_path)
        if not quiet:
            print(
                f"Run report ({len(self.failures)} failed lessons): {self.report_path}"
            )


def failures_to_filters(path: str) -> Dict:
    """{(language, level, topic): {exercise_type: set(lesson_numbers) | None}}.

    Only the failed lessons are regenerated (None = every missing lesson of that
    type). Legacy failure files (one entry per old "combination") map to None.
    """
    with open(path) as f:
        data = json.load(f)
    out: Dict = {}
    for fail in data.get("failures", []):
        if "combination" in fail:  # legacy format
            combo, n = fail["combination"], None
        else:
            combo, n = fail, fail.get("lesson_number")
        key = (combo["language"], combo["level"], combo["topic"])
        et = combo.get("exercise_type")
        et = "pairs" if et == "vocabulary" else et
        entry = out.setdefault(key, {})
        if n is None:
            entry[et] = None
        elif et not in entry:
            entry[et] = {int(n)}
        elif entry[et] is not None:
            entry[et].add(int(n))
    return out


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Generate AHLingo exercises (curriculum-first, batched, validated)"
    )
    p.add_argument("--config", default=str(DEFAULT_CONFIG), help="Path to config JSON")
    p.add_argument("--db-path", default=str(DEFAULT_DB), help="Output SQLite database")
    g = p.add_argument_group("selection")
    g.add_argument("--languages", help="Comma-separated, e.g. French,Ukrainian")
    g.add_argument("--levels", help="Comma-separated, e.g. beginner,advanced")
    g.add_argument(
        "--topics", help="Topics (they contain commas: separate several with ';')"
    )
    g.add_argument(
        "--exercise-types",
        help="Comma-separated: pairs,conversations,translations,fill_in_blank",
    )
    g.add_argument(
        "--max-units",
        "--max-combinations",
        dest="max_units",
        type=int,
        help="Limit number of units (testing)",
    )
    g.add_argument(
        "--add-language", help="Generate everything for a language not in the config"
    )
    g.add_argument("--add-level", help="Generate everything for a new level")
    g.add_argument("--add-topic", help="Generate everything for a new topic")
    g.add_argument(
        "--retry-failures",
        help="Failures JSON from a previous run: regenerate only the failed lessons",
    )
    m = p.add_argument_group("LLM endpoint (CLI > env AHLINGO_LLM_* > config)")
    m.add_argument("--base-url")
    m.add_argument("--api-key")
    m.add_argument("--model", "--generation-model", dest="model")
    m.add_argument("--validation-base-url")
    m.add_argument("--validation-api-key")
    m.add_argument("--validation-model")
    t = p.add_argument_group("generation settings (override config)")
    t.add_argument(
        "--lessons", type=int, help="Lessons (= exercises per type) per unit"
    )
    t.add_argument(
        "--batch-size",
        action="append",
        default=[],
        metavar="TYPE=N",
        help="Per-type batch size, e.g. conversations=5 (repeatable); TYPE may be 'all'",
    )
    t.add_argument("--concurrency", type=int, help="Units processed in parallel")
    t.add_argument("--generation-thinking", choices=["on", "off"])
    t.add_argument("--validation-thinking", choices=["on", "off"])
    t.add_argument(
        "--validation-batch-size",
        type=int,
        help="Items per validation call (keep ~10 with thinking on)",
    )
    t.add_argument(
        "--no-think",
        action="store_true",
        help="Thinking off for generation AND validation",
    )
    t.add_argument(
        "--no-validate",
        action="store_true",
        help="Skip LLM validation (deterministic + similarity checks only)",
    )
    t.add_argument("--repair-rounds", type=int)
    t.add_argument(
        "--dictionary",
        choices=["on", "off"],
        help="Wiktionary grounding of vocabulary (generation_settings.dictionary)",
    )
    t.add_argument(
        "--dictionary-dir", help="Directory with <code>.sqlite dictionary indexes"
    )
    t.add_argument(
        "--languagetool",
        choices=["on", "off"],
        help="LanguageTool grammar check (generation_settings.languagetool)",
    )
    o = p.add_argument_group("misc")
    o.add_argument(
        "--dry-run", action="store_true", help="Run against a temporary copy of the DB"
    )
    o.add_argument("--debug", action="store_true")
    o.add_argument("--failures-dir", default="logs/generation")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.WARNING,
        format="%(levelname)s %(message)s",
    )
    config = load_config(args.config)
    gs = config.get("generation_settings", {})
    settings = PipelineSettings.from_config(gs)

    if args.lessons:
        settings.lessons_per_unit = args.lessons
    for spec in args.batch_size:
        k, _, v = spec.partition("=")
        if k == "all":
            for key in settings.batch_sizes:
                settings.batch_sizes[key] = int(v)
        else:
            settings.batch_sizes[k.strip()] = int(v)
    if args.generation_thinking:
        settings.thinking_generation = args.generation_thinking == "on"
    if args.validation_thinking:
        settings.thinking_validation = args.validation_thinking == "on"
    if args.validation_batch_size:
        settings.validation_batch_size = args.validation_batch_size
    if args.no_think:
        settings.thinking_generation = settings.thinking_validation = False
    if args.no_validate:
        settings.validate = False
    if args.repair_rounds is not None:
        settings.repair_rounds = args.repair_rounds
    if args.dictionary:
        settings.dictionary.enabled = args.dictionary == "on"
    if args.dictionary_dir:
        settings.dictionary.index_dir = args.dictionary_dir
    if args.languagetool:
        settings.languagetool.enabled = args.languagetool == "on"

    try:
        gen_overrides = {
            "base_url": args.base_url,
            "api_key": args.api_key,
            "model": args.model,
        }
        gen_settings = load_llm_settings(config, "generation", overrides=gen_overrides)
        val_settings = load_llm_settings(
            config,
            "validation",
            overrides={
                "base_url": args.validation_base_url,
                "api_key": args.validation_api_key,
                "model": args.validation_model,
            },
            generation_overrides=gen_overrides,
        )
        gen_client = LLMClient(settings=gen_settings, debug=args.debug)
        val_client = (
            gen_client
            if val_settings == gen_settings
            else LLMClient(settings=val_settings, debug=args.debug)
        )
        gen_client.verify_model()
        if val_client is not gen_client:
            val_client.verify_model()
    except LLMConfigError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    languages = _split(args.languages)
    levels = _split(args.levels)
    topics = _split_topics(args.topics, config["topics"])
    types = _split(args.exercise_types) or config["exercise_types"]
    unknown = [t for t in types if t not in EXERCISE_TYPES]
    if unknown:
        print(
            f"ERROR: unknown exercise types {unknown}; choose from {EXERCISE_TYPES}",
            file=sys.stderr,
        )
        return 2
    if args.add_language:
        languages = [args.add_language]
    if args.add_level:
        levels = [args.add_level]
    if args.add_topic:
        topics = [args.add_topic]

    generator = ContentGenerator(
        config,
        args.db_path,
        gen_client,
        val_client,
        settings,
        concurrency=args.concurrency or gs.get("concurrency", 2),
        dry_run=args.dry_run,
        failures_dir=args.failures_dir,
    )

    lesson_filters = None
    if args.retry_failures:
        lesson_filters = failures_to_filters(args.retry_failures)
        # --languages / --levels / --topics narrow the retry to those units.
        lesson_filters = {
            k: v
            for k, v in lesson_filters.items()
            if (not languages or k[0] in languages)
            and (not levels or k[1].lower() in {l.lower() for l in levels})
            and (not topics or k[2] in topics)
        }
        units = [
            {"language": k[0], "level": k[1], "topic": k[2]} for k in lesson_filters
        ]
        types = sorted(
            {et for f in lesson_filters.values() for et in f}, key=EXERCISE_TYPES.index
        )
        print(f"Retrying failed lessons in {len(units)} unit(s): {lesson_filters}")
    else:
        units = generator.units(languages, levels, topics)
    if args.max_units:
        units = units[: args.max_units]
    generator.run(units, types, lesson_filters)
    return 0


if __name__ == "__main__":
    sys.exit(main())
