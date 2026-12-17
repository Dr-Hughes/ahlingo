#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Build pronunciation-audio packs (one SQLite file per language x level x topic
unit) from a generated database, for the app to download.

Every target-language text the app speaks gets an Opus/WebM clip: pair words
(with the DB stress), translation targets, filled-in fill-in-the-blank
sentences and conversation turns. Voices are configured per language under
"audio" in content/generation/config/database_generation.json. Clips are
cached under ~/.cache/ahlingo/audio/, so a re-run only synthesises new text;
packs whose content didn't change keep their file name.

Needs the "audio" extra (uv sync --extra audio) and ffmpeg with libopus.
Models are untrusted data, so run with -I.

Usage (from the repo root):
    uv run --extra audio python -I content/generate_audio.py \\
        --db database/languageLearningDatabase_v2.db --languages fr,uk
    uv run --extra audio python -I content/generate_audio.py --db X.db --dry-run
    uv run --extra audio python -I content/generate_audio.py --db X.db --verify
"""

import argparse
import json
import logging
import sys
import time
from pathlib import Path

CONTENT_DIR = Path(__file__).resolve().parent
REPO_ROOT = CONTENT_DIR.parent
sys.path.insert(0, str(CONTENT_DIR))

from generation.core import audio_packs as ap  # noqa: E402

DEFAULT_CONFIG = CONTENT_DIR / "generation" / "config" / "database_generation.json"
LICENSES = CONTENT_DIR / "generation" / "audio_licenses.md"


def load_audio_config(path: Path) -> dict:
    cfg = json.loads(Path(path).read_text(encoding="utf-8")).get("audio")
    if not cfg or not cfg.get("languages"):
        sys.exit(f"no 'audio.languages' block in {path}")
    return cfg


def summarise(units):
    n = sum(len(u.clips) for u in units)
    chars = sum(len(c.synth_text) for u in units for c in u.clips)
    by_kind = {}
    for u in units:
        for c in u.clips:
            by_kind[c.kind] = by_kind.get(c.kind, 0) + 1
    return n, chars, by_kind


def run_language(code, units, lang_cfg, fmt, cache, out_dir, prune, log):
    backend = ap.make_backend(code, lang_cfg)
    produce = ap.backend_producer(backend, fmt)
    last = [0.0]

    def progress(done, total):
        now = time.monotonic()
        if now - last[0] > 10 or done == total:
            last[0] = now
            log.info("%s: synthesised %d/%d", code, done, total)

    t0 = time.monotonic()
    clips, stats = ap.render_units(
        units,
        backend,
        produce,
        fmt.format_id,
        cache,
        workers=int(lang_cfg.get("workers", 4)),
        progress=progress,
    )
    lang_dir = out_dir / code
    written = []
    for u in units:
        rows = []  # (key, text, dur_ms, data)
        for c in u.clips:
            hit = clips.get((u.unit_id, c.key))
            if hit:
                rows.append((c.key, c.text, hit[1], hit[0]))
        written.append(
            ap.write_pack(
                lang_dir,
                code,
                u.unit_id,
                lang_cfg.get("voice", backend.voice_id),
                fmt.mime,
                rows,
            )
        )
    if prune:
        keep = {p.file for p in written}
        for p in ap.list_packs(lang_dir):
            if p.name not in keep:
                log.info("%s: removing stale pack %s", code, p.name)
                p.unlink()
    size = sum(p.size for p in written)
    log.info(
        "%s: %d packs, %d clips (%d cached, %d synthesised, %d failed), %.1f MB, %.0f s",
        code,
        len(written),
        stats.clips,
        stats.cached,
        stats.synthesised,
        len(stats.failed),
        size / 1e6,
        time.monotonic() - t0,
    )
    return written, stats


def main(argv=None):
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--db", required=True, help="Generated database (opened read-only)")
    p.add_argument(
        "--languages",
        help="Comma-separated language codes or names (default: all configured)",
    )
    p.add_argument(
        "--out",
        default="dist/audio",
        help="Output directory; packs go to <out>/<code>/",
    )
    p.add_argument("--config", default=str(DEFAULT_CONFIG))
    p.add_argument(
        "--cache-dir", help="Clip cache (default: audio.cache_dir in the config)"
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Count texts and estimate time; synthesise nothing",
    )
    p.add_argument(
        "--verify",
        action="store_true",
        help="Check every spoken text has a clip in --out; no synthesis",
    )
    p.add_argument("--debug", action="store_true")
    args = p.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    log = logging.getLogger("generate_audio")

    db = Path(args.db)
    if not db.exists():
        sys.exit(f"database not found: {db}")
    cfg = load_audio_config(Path(args.config))
    fmt = ap.AudioFormat.from_config(cfg.get("format", {}))
    wanted = [x.strip() for x in args.languages.split(",")] if args.languages else None
    all_units = ap.collect_units(db, wanted)
    langs = {c: u for c, u in all_units.items() if c in cfg["languages"]}
    for c in sorted(set(all_units) - set(langs)):
        log.warning("%s: no voice configured under audio.languages; skipped", c)
    if not langs:
        sys.exit("nothing to do: no configured language matched")
    out_dir = Path(args.out)

    if args.verify:
        bad = 0
        for code, units in langs.items():
            missing = ap.verify_packs(units, out_dir / code)
            n = sum(len(u.clips) for u in units)
            lost = sum(len(v) for v in missing.values())
            bad += lost
            print(
                f"{code}: {n - lost}/{n} spoken texts have a clip in {out_dir / code}"
            )
            for uid, texts in list(missing.items())[:10]:
                print(f"  {uid}: {len(texts)} missing, e.g. {texts[0][:70]!r}")
        sys.exit(1 if bad else 0)

    if args.dry_run:
        total_s = 0.0
        for code, units in langs.items():
            n, chars, kinds = summarise(units)
            rate = float(cfg["languages"][code].get("est_chars_per_sec", 500))
            total_s += chars / rate
            print(
                f"{code}: {len(units)} units, {n} clips, {chars:,} chars "
                f"({', '.join(f'{k} {v}' for k, v in sorted(kinds.items()))}); "
                f"about {chars / rate / 60:.1f} min if nothing is cached"
            )
        print(
            f"total: about {total_s / 60:.1f} min of synthesis (cached clips are reused)"
        )
        return

    cache = ap.AudioCache(args.cache_dir or cfg.get("cache_dir", ap.DEFAULT_CACHE_DIR))
    t0 = time.monotonic()
    failed = 0
    try:
        for code, units in langs.items():
            written, stats = run_language(
                code,
                units,
                cfg["languages"][code],
                fmt,
                cache,
                out_dir,
                prune=True,
                log=log,
            )
            failed += len(stats.failed)
    finally:
        cache.close()
    (out_dir / "LICENSES.md").write_text(
        LICENSES.read_text(encoding="utf-8"), encoding="utf-8"
    )
    log.info(
        "done in %.0f s; packs in %s (licences: %s)",
        time.monotonic() - t0,
        out_dir,
        out_dir / "LICENSES.md",
    )
    if failed:
        log.error(
            "%d texts failed to synthesise (their packs lack them); re-run to retry",
            failed,
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
