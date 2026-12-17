# -*- coding: utf-8 -*-
"""
Re-apply dictionary grounding (English Wiktionary via kaikki.org) to an
EXISTING generated database: vocabulary rows and the pair_exercises rows
derived from them (language_2_stressed, and language_2_content when a French
article is corrected).

Default is a dry run that only reports what would change; ``--apply`` writes
(one transaction; adds the nullable vocabulary.dict_source / dict_verified /
ipa columns first). Never run --apply on a DB that a generation run is still
writing to.

    uv run python content/database/enrich_vocabulary.py --db database/languageLearningDatabase_v2.db
    uv run python content/database/enrich_vocabulary.py --db database/languageLearningDatabase_v2.db --apply \
        --report logs/generation/enrich_v2.json
"""

import argparse
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

CONTENT_DIR = Path(__file__).resolve().parent.parent
if str(CONTENT_DIR) not in sys.path:
    sys.path.insert(0, str(CONTENT_DIR))

from generation.core.quality_layers import FALLBACK_CODES  # noqa: E402
from generation.utils.dictionary import DEFAULT_INDEX_DIR, get_dictionary  # noqa: E402

FIELDS = ("stressed", "gender", "plural", "display_form", "case_government")


def _codes(conn) -> dict:
    cols = {r[1] for r in conn.execute("PRAGMA table_info(languages)")}
    out = {}
    for row in conn.execute(
        "SELECT id, language"
        + (", code" if "code" in cols else ", NULL")
        + " FROM languages"
    ):
        out[row[0]] = (row[1], row[2] or FALLBACK_CODES.get(row[1]))
    return out


def plan(conn, index_dir: str, languages=None):
    """Compute per-row updates without writing. Returns (updates, counts, examples)."""
    conn.row_factory = sqlite3.Row
    codes = _codes(conn)
    counts = defaultdict(Counter)
    examples = defaultdict(list)
    updates = []
    for row in conn.execute("SELECT * FROM vocabulary ORDER BY id"):
        language, code = codes.get(row["language_id"], (None, None))
        if languages and language not in languages:
            continue
        d = get_dictionary(code, index_dir)
        c = counts[language]
        c["rows"] += 1
        if d is None:
            c["no_index"] += 1
            continue
        item = dict(row)
        item["gender"] = item.get("gender") or "none"
        before = {f: item.get(f) for f in FIELDS}
        res = d.enrich(item)
        if not res.found:
            c["not_found"] += 1
        else:
            c["found"] += 1
            c["verified" if res.verified else "gloss_mismatch"] += 1
        new = {f: item.get(f) for f in FIELDS}
        new["gender"] = None if new["gender"] in (None, "none") else new["gender"]
        before["gender"] = (
            None if before["gender"] in (None, "none") else before["gender"]
        )
        changed = {
            f: (before[f], new[f])
            for f in FIELDS
            if (before[f] or None) != (new[f] or None)
        }
        if before["stressed"] is None and new["stressed"]:
            c["stressed_filled_from_null"] += 1
        for f, (a, b) in changed.items():
            c[f"changed_{f}"] += 1
            if len(examples[(language, f)]) < 25:
                examples[(language, f)].append(
                    {
                        "display_form": row["display_form"],
                        "english": row["english"],
                        "from": a,
                        "to": b,
                    }
                )
        upd = {
            "id": row["id"],
            "set": {f: new[f] for f in changed},
            "dict_source": item.get("_dict_source"),
            "dict_verified": item.get("_dict_verified"),
            "ipa": item.get("_ipa") or (row["ipa"] if "ipa" in row.keys() else None),
        }
        updates.append(upd)
        if changed:
            c["rows_changed"] += 1
    # pair rows that would change with their vocabulary
    by_id = {u["id"]: u for u in updates if u["set"]}
    pc = Counter()
    if by_id:
        for pr in conn.execute(
            "SELECT id, vocabulary_id, language_2_content, language_2_stressed FROM pair_exercises WHERE vocabulary_id IS NOT NULL"
        ):
            u = by_id.get(pr["vocabulary_id"])
            if not u:
                continue
            if "stressed" in u["set"] and (pr["language_2_stressed"] or None) != (
                u["set"]["stressed"] or None
            ):
                pc["pair_stressed"] += 1
            if (
                "display_form" in u["set"]
                and pr["language_2_content"] != u["set"]["display_form"]
            ):
                pc["pair_content"] += 1
    return updates, counts, examples, pc


def apply_updates(db_path: str, updates):
    from database.database_manager import LanguageDB  # adds the nullable columns

    LanguageDB(db_path).conn.close()
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("BEGIN")
        for u in updates:
            sets = dict(u["set"])
            sets["dict_source"] = u["dict_source"]
            sets["dict_verified"] = u["dict_verified"]
            sets["ipa"] = u["ipa"]
            cols = ", ".join(f"{k} = ?" for k in sets)
            conn.execute(
                f"UPDATE vocabulary SET {cols} WHERE id = ?", (*sets.values(), u["id"])
            )
            if "stressed" in u["set"]:
                conn.execute(
                    "UPDATE pair_exercises SET language_2_stressed = ? WHERE vocabulary_id = ?",
                    (u["set"]["stressed"], u["id"]),
                )
            if "display_form" in u["set"]:
                conn.execute(
                    "UPDATE pair_exercises SET language_2_content = ? WHERE vocabulary_id = ?",
                    (u["set"]["display_form"], u["id"]),
                )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def main(argv=None):
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--db", required=True)
    p.add_argument("--index-dir", default=DEFAULT_INDEX_DIR)
    p.add_argument("--languages", help="Comma-separated subset, e.g. Ukrainian")
    p.add_argument(
        "--apply", action="store_true", help="Write the changes (default: dry run)"
    )
    p.add_argument("--report", help="Write counts + examples as JSON here")
    args = p.parse_args(argv)
    langs = [x.strip() for x in args.languages.split(",")] if args.languages else None
    ro = sqlite3.connect(f"file:{Path(args.db).resolve()}?mode=ro", uri=True)
    updates, counts, examples, pc = plan(ro, args.index_dir, langs)
    ro.close()
    for lang, c in counts.items():
        print(f"{lang}: " + ", ".join(f"{k}={v}" for k, v in sorted(c.items())))
    print(
        "pair_exercises rows: "
        + (", ".join(f"{k}={v}" for k, v in pc.items()) or "no changes")
    )
    for (lang, f), ex in examples.items():
        print(f"--- {lang} {f}")
        for e in ex[:8]:
            print(
                f"    {e['display_form']!r} ({e['english']}): {e['from']!r} -> {e['to']!r}"
            )
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        json.dump(
            {
                "counts": {k: dict(v) for k, v in counts.items()},
                "pairs": dict(pc),
                "examples": {f"{l}:{f}": e for (l, f), e in examples.items()},
            },
            open(args.report, "w"),
            ensure_ascii=False,
            indent=1,
        )
    if args.apply:
        apply_updates(args.db, updates)
        print(f"applied to {args.db}")
    else:
        print("dry run: nothing written (use --apply)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
