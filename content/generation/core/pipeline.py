# -*- coding: utf-8 -*-
"""
Per-unit generation pipeline (unit = language x level x topic).

    spine (lessons + vocabulary)  ->  pairs (derived from vocabulary)
                                  ->  conversations / translations / fill_in_blank

Every generated item goes through, in order of cost:

    1. deterministic checks  (free; generation/utils/checks.py)
    2. similarity / dedupe   (free; against the DB and items accepted this run)
    3. batched LLM validation (one call per batch, per-item verdicts)

Rejected items (and only those) are regenerated in a repair turn that carries
their issues as feedback, for at most ``repair_rounds`` rounds. Accepted items
are written in one transaction per batch.
"""

import logging
import re
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from generation.core import exercise_generator as gen
from generation.core.batch_validator import validate_batch
from generation.core.llm_client import CallRecord, LLMClient
from generation.core.quality_layers import DictionarySettings, QualityLayers
from generation.utils.grammar_check import GrammarSettings
from generation.utils.checks import (
    SimilarityIndex,
    deterministic_issues,
    fill_in_blank_issues,
    fold,
    normalize_item,
    pair_set_issues,
    transliterate_ukrainian,
)
from generation.core.batch_validator import Verdict

# Reviewer issues that only concern the Ukrainian stress mark or the case/aspect
# note. Those fields are judged by separate flags (and dropped when doubted), so
# such issues alone must not reject an otherwise good word.
_STRESS_NOTE_RE = re.compile(
    r"stress|наголос|U\+0301|accent mark|case[\s_/-]*(?:/\s*aspect\s*)?(?:note|government)|aspect note|\bthe note\b",
    re.I,
)
_STAGE_RANK = {
    "check": 0,
    "grammar": 1,
    "validation": 2,
    "similarity": 3,
    "validation_error": 4,
}


def _issue_key(issues: Sequence[str]) -> Tuple[str, ...]:
    """Issues without quoted specifics, for 'same failure again' detection."""
    return tuple(
        sorted(re.sub(r"'[^']*'|\d+", "_", i).strip().lower() for i in issues or [])
    )


EXERCISE_TYPES = ("pairs", "conversations", "translations", "fill_in_blank")
GENERATED_TYPES = ("conversations", "translations", "fill_in_blank")


@dataclass
class PipelineSettings:
    lessons_per_unit: int = 10
    vocab_per_lesson: int = 6
    min_pairs: int = 5
    # Extra vocabulary items requested per lesson; the best vocab_per_lesson
    # accepted ones are kept (dictionary-verified first, then validator score).
    vocab_overgenerate: int = 2
    # Lessons left with < min_pairs words get one small call for the missing words.
    vocab_topup: bool = True
    # An item failing a repair round with the same issues again is regenerated
    # from scratch instead of being repaired once more.
    fresh_on_repeat: bool = True
    batch_sizes: Dict[str, int] = field(
        default_factory=lambda: {
            "vocabulary": 10,
            "conversations": 5,
            "translations": 10,
            "fill_in_blank": 10,
        }
    )
    validation_batch_size: int = 10
    repair_rounds: int = 2
    validation_threshold: int = 6
    similarity_threshold: float = 0.6
    require_unambiguous_fill_in_blank: bool = True
    thinking_generation: bool = False
    thinking_validation: bool = True
    validate: bool = True
    dedupe_prompt_limit: int = 150
    validation_max_tokens: int = 32768
    temperatures: Dict[str, Optional[float]] = field(default_factory=dict)
    # Model-independent layers (off unless configured; see quality_layers.py)
    dictionary: DictionarySettings = field(default_factory=DictionarySettings)
    languagetool: GrammarSettings = field(
        default_factory=lambda: GrammarSettings(enabled=False)
    )

    @classmethod
    def from_config(cls, gs: Dict[str, Any]) -> "PipelineSettings":
        s = cls()
        mapping = {
            "lessons_per_combination": "lessons_per_unit",
            "lessons_per_unit": "lessons_per_unit",
            "vocab_per_lesson": "vocab_per_lesson",
            "min_pairs": "min_pairs",
            "vocab_overgenerate": "vocab_overgenerate",
            "vocab_topup": "vocab_topup",
            "fresh_on_repeat": "fresh_on_repeat",
            "validation_batch_size": "validation_batch_size",
            "repair_rounds": "repair_rounds",
            "validation_threshold": "validation_threshold",
            "similarity_threshold": "similarity_threshold",
            "require_unambiguous_fill_in_blank": "require_unambiguous_fill_in_blank",
            "thinking_generation": "thinking_generation",
            "thinking_validation": "thinking_validation",
            "validate": "validate",
            "dedupe_prompt_limit": "dedupe_prompt_limit",
            "validation_max_tokens": "validation_max_tokens",
        }
        for key, attr in mapping.items():
            if gs.get(key) is not None:
                setattr(s, attr, gs[key])
        if gs.get("batch_sizes"):
            s.batch_sizes.update(
                {k: int(v) for k, v in gs["batch_sizes"].items() if k != "comment"}
            )
        temps = gs.get("exercise_temperatures") or {}
        s.temperatures = {
            k: v for k, v in temps.items() if k != "comment" and v is not None
        }
        s.dictionary = DictionarySettings.from_config(gs.get("dictionary"))
        lt = gs.get("languagetool")
        s.languagetool = (
            GrammarSettings.from_config(lt)
            if lt is not None
            else GrammarSettings(enabled=False)
        )
        return s


class Stats:
    """Thread-safe counters + per-stage LLM accounting."""

    def __init__(self):
        self._lock = threading.Lock()
        self.counts: Dict[str, int] = defaultdict(int)
        self.llm: Dict[str, Dict[str, float]] = defaultdict(lambda: defaultdict(float))

    def inc(self, key: str, n: int = 1):
        with self._lock:
            self.counts[key] += n

    def record(self, stage: str):
        def _rec(rec: CallRecord):
            with self._lock:
                d = self.llm[stage]
                d["calls"] += 1
                d["requests"] += rec.requests
                d["failed_calls"] += 0 if rec.success else 1
                d["parse_failures"] += rec.parse_failures
                d["request_errors"] += rec.request_errors
                d["truncated"] += rec.truncated
                d["prompt_tokens"] += rec.prompt_tokens
                d["cached_tokens"] += rec.cached_tokens
                d["completion_tokens"] += rec.completion_tokens
                d["reasoning_tokens"] += rec.reasoning_tokens
                d["seconds"] += rec.seconds

        return _rec

    def as_dict(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "counts": dict(sorted(self.counts.items())),
                "llm": {k: dict(v) for k, v in self.llm.items()},
            }


def _public(item: Dict) -> Dict:
    return {k: v for k, v in item.items() if not k.startswith("_")}


class UnitPipeline:
    def __init__(
        self,
        gen_client: LLMClient,
        val_client: LLMClient,
        settings: PipelineSettings,
        language: str,
        level: str,
        topic: str,
        store=None,
        write: bool = True,
        stats: Optional[Stats] = None,
        log=print,
    ):
        self.gen_client = gen_client
        self.val_client = val_client
        self.s = settings
        self.language, self.level, self.topic = language, level, topic
        self.store = store
        self.write = write and store is not None
        self.stats = stats or Stats()
        self.log = log
        self.failures: List[Dict] = []
        self.last_failed: List[Dict] = []
        self.accepted: Dict[str, List[Dict]] = defaultdict(list)
        self.spine: List[Dict] = []
        self.quality = QualityLayers(
            language, settings.dictionary, settings.languagetool, store, self.stats
        )

    # ------------------------------------------------------------ helpers
    @property
    def tag(self) -> str:
        return f"[{self.language}/{self.level}/{self.topic}]"

    def _existing(self, exercise_type: str) -> Dict[str, List[str]]:
        """Existing items: same topic first (for similarity), then level-wide (prompt)."""
        if self.store is None:
            return {"topic": [], "level": []}
        same = self.store.existing_texts(
            self.language, self.level, exercise_type, self.topic
        )
        level_wide = self.store.existing_texts(self.language, self.level, exercise_type)
        seen = set(same)
        ordered = same + [t for t in level_wide if t not in seen]
        return {"topic": same, "level": ordered}

    def _fail(self, exercise_type: str, entry: Dict, history: List[Dict]):
        self.stats.inc(f"{exercise_type}.final_failures")
        self.failures.append(
            {
                "language": self.language,
                "level": self.level,
                "topic": self.topic,
                "exercise_type": exercise_type,
                "lesson_number": entry.get("lesson_number"),
                "stage": entry.get("stage"),
                "issues": entry.get("issues"),
                "attempts": history,
                "item": _public(entry.get("item") or {}),
            }
        )

    # ------------------------------------------------------------ core loop
    def _lesson(self, lesson_number) -> Optional[Dict]:
        return next(
            (l for l in self.spine if l["lesson_number"] == lesson_number), None
        )

    def _forgive_vocab_verdict(self, item: Dict, v: Verdict) -> Verdict:
        """A vocabulary word rejected ONLY over its stress mark / case note is kept
        (the doubted field is dropped below unless it comes from the dictionary)."""
        own = [i for i in v.issues if not i.startswith("reviewer ")]
        doubted = {k for k, ok in v.flags.items() if ok is False}
        if any(not _STRESS_NOTE_RE.search(i) for i in own):
            return v
        if not own and not doubted:
            return v  # no reason given at all: keep the rejection
        if (
            not own
            and v.score is not None
            and v.score < self.s.validation_threshold - 2
        ):
            return v
        flags = dict(v.flags)
        text = " ".join(own).lower()
        if "stress" in text or "наголос" in text or "u+0301" in text:
            flags["stress_correct"] = False
        if "note" in text or "government" in text:
            flags["case_note_correct"] = False
        self.stats.inc("vocabulary.accepted_despite_stress_note")
        return Verdict(True, v.score, [], flags=flags)

    def _prune(
        self,
        exercise_type: str,
        failed: List[Dict],
        accepted: List[Dict],
        quota: Optional[Dict[int, int]],
    ) -> List[Dict]:
        """With a per-lesson quota (vocabulary), only repair as many failed items as
        the lesson still needs; the rest are surplus (over-generated) and dropped."""
        if not quota:
            return failed
        have: Dict[Any, int] = defaultdict(int)
        for it in accepted:
            have[it.get("lesson_number")] += 1
        used: Dict[Any, int] = defaultdict(int)
        kept = []
        for f in sorted(failed, key=lambda f: _STAGE_RANK.get(f["stage"], 9)):
            ln = f["item"].get("lesson_number")
            if used[ln] < quota.get(ln, 0) - have[ln]:
                used[ln] += 1
                kept.append(f)
            else:
                self.stats.inc(f"{exercise_type}.surplus_dropped")
        return kept

    def _repair(
        self, exercise_type: str, failed: List[Dict], prompt_existing: Sequence[str]
    ) -> List[Dict]:
        payload = [
            {
                "item": _public(f["item"]),
                "issues": f["issues"],
                "lesson_number": f["lesson_number"],
                "_key": f["item"]["_key"],
            }
            for f in failed
        ]
        repaired: List[Dict] = []
        size = max(1, self.s.batch_sizes.get(exercise_type, 10))
        for start in range(0, len(payload), size):
            chunk = payload[start : start + size]
            out = gen.repair_items(
                self.gen_client,
                exercise_type,
                self.language,
                self.level,
                self.topic,
                self.spine,
                chunk,
                existing=prompt_existing,
                thinking=self.s.thinking_generation,
                dedupe_limit=self.s.dedupe_prompt_limit,
                on_record=self.stats.record(f"repair_{exercise_type}"),
            )
            if out is None:
                continue
            for new, old in zip(out, chunk):
                new["_key"] = old["_key"]
                repaired.append(new)
        return repaired

    def _fresh(
        self, exercise_type: str, failed: List[Dict], prompt_existing: Sequence[str]
    ) -> List[Dict]:
        """Write brand-new items for failures that a repair did not fix (same issues twice)."""
        out: List[Dict] = []
        if not failed:
            return out
        self.stats.inc(f"{exercise_type}.fresh_regenerations", len(failed))
        if exercise_type == "vocabulary":
            by_lesson: Dict[Any, List[Dict]] = defaultdict(list)
            for f in failed:
                by_lesson[f["lesson_number"]].append(f)
            for ln, fs in by_lesson.items():
                lesson = self._lesson(ln)
                if lesson is None:
                    continue
                items = gen.generate_lesson_vocab(
                    self.gen_client,
                    self.language,
                    self.level,
                    self.topic,
                    self.spine,
                    lesson,
                    len(fs),
                    have=list(lesson.get("vocabulary") or []),
                    existing_vocab=prompt_existing,
                    thinking=self.s.thinking_generation,
                    dedupe_limit=self.s.dedupe_prompt_limit,
                    on_record=self.stats.record("fresh_vocabulary"),
                    temperature=self.s.temperatures.get("vocabulary"),
                )
                for new, f in zip(items or [], fs):
                    new["_key"] = f["item"]["_key"]
                    out.append(new)
            return out
        pairs = [(f, self._lesson(f["lesson_number"])) for f in failed]
        pairs = [(f, l) for f, l in pairs if l is not None]
        if not pairs:
            return out
        items = gen.generate_exercises(
            self.gen_client,
            exercise_type,
            self.language,
            self.level,
            self.topic,
            self.spine,
            [l for _, l in pairs],
            existing=prompt_existing,
            thinking=self.s.thinking_generation,
            dedupe_limit=self.s.dedupe_prompt_limit,
            on_record=self.stats.record(f"fresh_{exercise_type}"),
            temperature=self.s.temperatures.get(exercise_type),
        )
        for new, (f, _) in zip(items or [], pairs):
            new["_key"] = f["item"]["_key"]
            out.append(new)
        return out

    def process(
        self,
        exercise_type: str,
        items: List[Dict],
        sim: SimilarityIndex,
        prompt_existing: Sequence[str],
        quota: Optional[Dict[int, int]] = None,
        record: bool = True,
    ) -> List[Dict]:
        """auto-fix -> checks -> similarity -> batched validation -> repair (only failures).

        ``quota`` ({lesson_number: n}): stop repairing a lesson's failures once it
        has n accepted items (over-generated vocabulary). ``record=False``: final
        failures are left in ``self.last_failed`` (with their history) for the
        caller to record, instead of being reported here.
        """
        accepted: List[Dict] = []
        history: Dict[Any, List[Dict]] = defaultdict(list)
        for n, it in enumerate(items):
            it.setdefault("_key", (it.get("lesson_number"), n))
        pending = items
        failed: List[Dict] = []
        finals: List[Dict] = []

        for rnd in range(self.s.repair_rounds + 1):
            self.stats.inc(
                (
                    f"{exercise_type}.items_generated"
                    if rnd == 0
                    else f"{exercise_type}.items_repaired"
                ),
                len(pending),
            )
            failed, survivors, rows = [], [], {}
            batch_sim = SimilarityIndex(exercise_type, self.s.similarity_threshold)
            for it in pending:
                for fix in normalize_item(exercise_type, it, self.language):
                    self.stats.inc(f"{exercise_type}.autofix_{fix}")
                dict_issues = (
                    self.quality.enrich_vocab(it)
                    if exercise_type == "vocabulary"
                    else []
                )
                if exercise_type == "fill_in_blank":
                    issues, row = fill_in_blank_issues(it, self.language)
                    if row:
                        rows[id(it)] = row
                else:
                    issues = deterministic_issues(exercise_type, it, self.language)
                issues = issues + dict_issues
                if issues:
                    self.stats.inc(f"{exercise_type}.check_failures")
                    failed.append({"item": it, "issues": issues, "stage": "check"})
                    continue
                grammar = self.quality.grammar_issues(exercise_type, it)
                if grammar:
                    self.stats.inc(f"{exercise_type}.grammar_failures")
                    failed.append({"item": it, "issues": grammar, "stage": "grammar"})
                    continue
                dup = sim.check(it) or batch_sim.check(it)
                if exercise_type == "vocabulary" and not dup:
                    dup = sim.check_text(
                        it.get("display_form", "")
                    ) or batch_sim.check_text(it.get("display_form", ""))
                if exercise_type == "vocabulary" and self.language == "Ukrainian":
                    it["transliteration"] = transliterate_ukrainian(it["display_form"])
                if dup:
                    self.stats.inc(f"{exercise_type}.similarity_failures")
                    failed.append(
                        {
                            "item": it,
                            "issues": [dup + "; write something different"],
                            "stage": "similarity",
                        }
                    )
                    continue
                batch_sim.add(it)
                survivors.append(it)

            if survivors and self.s.validate:
                verdicts = validate_batch(
                    self.val_client,
                    exercise_type,
                    self.language,
                    self.level,
                    self.topic,
                    [_public(dict(it, **rows.get(id(it), {}))) for it in survivors],
                    threshold=self.s.validation_threshold,
                    require_unambiguous=self.s.require_unambiguous_fill_in_blank,
                    thinking=self.s.thinking_validation,
                    batch_size=self.s.validation_batch_size,
                    max_tokens=self.s.validation_max_tokens,
                    on_record=self.stats.record(f"validate_{exercise_type}"),
                )
            else:
                verdicts = [None] * len(survivors)

            for it, v in zip(survivors, verdicts):
                if (
                    v is not None
                    and not v.passed
                    and not v.error
                    and exercise_type == "vocabulary"
                ):
                    v = self._forgive_vocab_verdict(it, v)
                if v is None or v.passed:
                    it["_score"] = v.score if v else None
                    if v is not None and exercise_type == "vocabulary":
                        # Don't ship stress marks / case notes the reviewer doubts.
                        # ...unless the field comes from the dictionary.
                        if v.flags.get(
                            "stress_correct"
                        ) is False and not self.quality.protected(it, "stressed"):
                            it["stressed"] = None
                            self.stats.inc("vocabulary.stress_dropped")
                        if v.flags.get(
                            "case_note_correct"
                        ) is False and not self.quality.protected(
                            it, "case_government"
                        ):
                            it["case_government"] = None
                            self.stats.inc("vocabulary.case_note_dropped")
                    if exercise_type == "fill_in_blank":
                        it["_row"] = rows[id(it)]
                    accepted.append(it)
                    sim.add(it)
                    if exercise_type == "vocabulary":
                        sim.add_text(it.get("display_form", ""))
                    self.stats.inc(f"{exercise_type}.accepted")
                    if rnd > 0:
                        self.stats.inc(f"{exercise_type}.accepted_after_repair")
                elif v.error:
                    self.stats.inc(f"{exercise_type}.validation_errors")
                    failed.append(
                        {"item": it, "issues": v.issues, "stage": "validation_error"}
                    )
                else:
                    self.stats.inc(f"{exercise_type}.validation_failures")
                    failed.append(
                        {
                            "item": it,
                            "issues": v.issues,
                            "stage": "validation",
                            "score": v.score,
                        }
                    )

            failed = self._prune(exercise_type, failed, accepted, quota)
            for f in failed:
                f["lesson_number"] = f["item"].get("lesson_number")
                history[f["item"]["_key"]].append(
                    {
                        "round": rnd,
                        "stage": f["stage"],
                        "issues": f["issues"],
                        "score": f.get("score"),
                        "item": _public(f["item"]),
                    }
                )
            if not failed or rnd == self.s.repair_rounds:
                break

            # Same stage + same issues as in the previous round: the repair did not
            # help, so write a fresh item instead of repairing the same one again.
            to_fresh, to_repair = [], []
            for f in failed:
                h = history[f["item"]["_key"]]
                repeat = (
                    self.s.fresh_on_repeat
                    and len(h) >= 2
                    and h[-1]["stage"] == h[-2]["stage"]
                    and _issue_key(h[-1]["issues"]) == _issue_key(h[-2]["issues"])
                )
                (to_fresh if repeat else to_repair).append(f)
            self.log(
                f"  {self.tag} {exercise_type}: {len(failed)} rejected, repairing (round {rnd + 1})"
                + (f", {len(to_fresh)} regenerated from scratch" if to_fresh else "")
            )
            repaired = self._repair(exercise_type, to_repair, prompt_existing)
            repaired += self._fresh(exercise_type, to_fresh, prompt_existing)
            # Items whose repair call failed stay failed.
            repaired_keys = {r["_key"] for r in repaired}
            finals += [f for f in failed if f["item"]["_key"] not in repaired_keys]
            failed = []
            if not repaired:
                break
            pending = repaired

        finals += failed
        for f in finals:
            f["_history"] = history[f["item"]["_key"]]
        self.last_failed = finals
        if record:
            for f in finals:
                self._fail(exercise_type, f, f["_history"])
        return accepted

    # ------------------------------------------------------------ spine
    def _select_vocab(
        self, accepted: Sequence[Dict], limit: int
    ) -> Dict[Any, List[Dict]]:
        """Best ``limit`` accepted words per lesson (dictionary-verified first, then
        validator score), kept in generation order."""
        by_lesson: Dict[Any, List[Tuple[int, Dict]]] = defaultdict(list)
        for idx, it in enumerate(accepted):
            by_lesson[it["lesson_number"]].append((idx, it))
        out: Dict[Any, List[Dict]] = {}
        for ln, lst in by_lesson.items():
            ranked = sorted(
                lst,
                key=lambda p: (
                    0 if p[1].get("_dict_verified") == 1 else 1,
                    -(p[1].get("_score") or 0),
                    p[0],
                ),
            )
            keep = sorted(ranked[: max(0, limit)], key=lambda p: p[0])
            if len(lst) > len(keep):
                self.stats.inc("vocabulary.surplus_unused", len(lst) - len(keep))
            out[ln] = [it for _, it in keep]
        return out

    def ensure_spine(self) -> List[Dict]:
        """Load the unit's lessons; generate missing ones; top up thin ones.

        * lesson not stored -> generated in a spine call with vocab_per_lesson +
          vocab_overgenerate words, of which the best vocab_per_lesson accepted are kept;
        * lesson stored with < min_pairs words (or a new lesson that ends up there
          after repair) -> one small call for its missing words; the lesson's title,
          situation and existing words (and exercises built on them) are kept.
        """
        s = self.s
        target = s.vocab_per_lesson
        extra = max(0, s.vocab_overgenerate)
        stored = (
            self.store.load_lessons(self.language, self.level, self.topic)
            if self.store
            else []
        )
        have = {
            l["lesson_number"]: l for l in stored if len(l["vocabulary"]) >= s.min_pairs
        }
        partial = {
            l["lesson_number"]: l
            for l in stored
            if len(l["vocabulary"]) < s.min_pairs
            and l["lesson_number"] <= s.lessons_per_unit
        }
        missing = [
            n
            for n in range(1, s.lessons_per_unit + 1)
            if n not in have and n not in partial
        ]
        if not missing and not (partial and s.vocab_topup):
            self.spine = sorted(
                list(have.values()) + list(partial.values()),
                key=lambda l: l["lesson_number"],
            )
            return self.spine

        existing = self._existing("vocabulary")
        sim = SimilarityIndex("vocabulary")
        for t in existing["topic"]:
            sim.add_text(t)
        for l in list(have.values()) + list(partial.values()):
            for v in l["vocabulary"]:
                sim.add_text(v["lemma"])
                sim.add_text(v["display_form"])

        new_lessons: List[Dict] = []
        size = max(1, s.batch_sizes.get("vocabulary", s.lessons_per_unit))
        for start in range(0, len(missing), size):
            chunk = missing[start : start + size]

            def fn(nums):
                return gen.generate_spine(
                    self.gen_client,
                    self.language,
                    self.level,
                    self.topic,
                    list(nums),
                    s.lessons_per_unit,
                    target + extra,
                    previous_lessons=sorted(
                        list(have.values()) + list(partial.values()) + new_lessons,
                        key=lambda l: l["lesson_number"],
                    ),
                    existing_vocab=existing["level"],
                    thinking=s.thinking_generation,
                    dedupe_limit=s.dedupe_prompt_limit,
                    on_record=self.stats.record("spine"),
                    temperature=s.temperatures.get("vocabulary"),
                )

            new_lessons += gen.generate_with_fallback(fn, chunk)

        self.spine = sorted(
            list(have.values()) + list(partial.values()) + new_lessons,
            key=lambda l: l["lesson_number"],
        )
        items = [
            dict(v, lesson_number=l["lesson_number"])
            for l in new_lessons
            for v in l["vocabulary"]
        ]
        pending_failures: List[Dict] = []
        chosen: Dict[Any, List[Dict]] = {}
        if items:
            accepted = self.process(
                "vocabulary",
                items,
                sim,
                existing["level"],
                quota={l["lesson_number"]: target for l in new_lessons},
                record=False,
            )
            pending_failures += self.last_failed
            chosen = self._select_vocab(accepted, target)

        # Top-up: lessons that are (still) below min_pairs get their missing words.
        added: Dict[Any, List[Dict]] = {}
        if s.vocab_topup:
            thin = [
                (l, chosen.get(l["lesson_number"], []))
                for l in new_lessons
                if len(chosen.get(l["lesson_number"], [])) < s.min_pairs
            ]
            thin += [(l, list(l["vocabulary"])) for l in partial.values()]
            for lesson, have_v in sorted(thin, key=lambda p: p[0]["lesson_number"]):
                ln = lesson["lesson_number"]
                need = target - len(have_v)
                if need <= 0:
                    continue
                self.stats.inc("vocabulary.topup_lessons")
                raw = gen.generate_lesson_vocab(
                    self.gen_client,
                    self.language,
                    self.level,
                    self.topic,
                    self.spine,
                    lesson,
                    need + extra,
                    have=have_v,
                    existing_vocab=existing["level"],
                    thinking=s.thinking_generation,
                    dedupe_limit=s.dedupe_prompt_limit,
                    on_record=self.stats.record("topup_vocabulary"),
                    temperature=s.temperatures.get("vocabulary"),
                )
                if not raw:
                    continue
                got = self.process(
                    "vocabulary",
                    raw,
                    sim,
                    existing["level"],
                    quota={ln: need},
                    record=False,
                )
                pending_failures += self.last_failed
                added[ln] = self._select_vocab(got, need).get(ln, [])
                self.stats.inc("vocabulary.topup_words", len(added[ln]))

        final_counts: Dict[Any, int] = {}
        for l in new_lessons:
            ln = l["lesson_number"]
            l["vocabulary"] = chosen.get(ln, []) + added.get(ln, [])
            final_counts[ln] = len(l["vocabulary"])
            self.accepted["vocabulary"].extend(l["vocabulary"])
        for ln, l in partial.items():
            final_counts[ln] = len(l["vocabulary"]) + len(added.get(ln, []))
            self.accepted["vocabulary"].extend(added.get(ln, []))
        # Only report word failures of lessons that ended up short of words.
        for f in pending_failures:
            if final_counts.get(f["lesson_number"], 0) < target:
                self._fail("vocabulary", f, f.get("_history", []))

        to_save = new_lessons + [
            dict(partial[ln], vocabulary=added[ln])
            for ln in added
            if ln in partial and added[ln]
        ]
        if self.write and to_save:
            self.store.save_lessons(self.language, self.level, self.topic, to_save)
            reloaded = {
                l["lesson_number"]: l
                for l in self.store.load_lessons(self.language, self.level, self.topic)
            }
            self.spine = [reloaded[n] for n in sorted(reloaded)]
        elif not self.write:
            for ln, l in partial.items():
                l["vocabulary"] = list(l["vocabulary"]) + added.get(ln, [])
        return self.spine

    # ------------------------------------------------------------ exercise types
    def _todo(
        self, exercise_type: str, lesson_filter: Optional[Iterable[int]]
    ) -> List[Dict]:
        wanted = set(lesson_filter) if lesson_filter is not None else None
        done = (
            self.store.done_lessons(
                self.language, self.level, self.topic, exercise_type
            )
            if self.store
            else set()
        )
        return [
            l
            for l in self.spine
            if (wanted is None or l["lesson_number"] in wanted)
            and l["lesson_number"] not in done
        ]

    def make_pairs(self, lessons: Sequence[Dict]):
        """A lesson's pairs exercise = its stored vocabulary (the same rows the app
        shows as the lesson's vocabulary), minus duplicate glosses/forms."""
        entries = []
        for l in lessons:
            vocab, seen_en, seen_tgt = [], set(), set()
            for v in list(l["vocabulary"])[
                : self.s.vocab_per_lesson + max(2, self.s.vocab_overgenerate)
            ]:
                en, tgt = fold(v.get("english", "")), fold(v.get("display_form", ""))
                if en in seen_en or tgt in seen_tgt:
                    self.stats.inc("pairs.duplicate_dropped")
                    continue
                seen_en.add(en)
                seen_tgt.add(tgt)
                vocab.append(v)
            issues = pair_set_issues(vocab, self.s.min_pairs)
            if issues:
                self._fail(
                    "pairs",
                    {
                        "lesson_number": l["lesson_number"],
                        "stage": "check",
                        "issues": issues,
                        "item": {"vocabulary": vocab},
                    },
                    [],
                )
                continue
            scores = [v.get("quality_score", v.get("_score")) for v in vocab]
            scores = [x for x in scores if x is not None]
            entries.append(
                {
                    "lesson_number": l["lesson_number"],
                    "item": {"grammar_note": None, "vocabulary": vocab},
                    "vocabulary": vocab,
                    "score": min(scores) if scores else None,
                }
            )
            self.stats.inc("pairs.accepted")
        self.accepted["pairs"].extend(entries)
        if self.write and entries:
            self.store.save_exercises(
                self.language, self.level, self.topic, "pairs", entries
            )

    def produce(self, exercise_type: str, lessons: Sequence[Dict]):
        if not lessons:
            return
        s = self.s
        existing = self._existing(exercise_type)
        sim = SimilarityIndex(exercise_type, s.similarity_threshold)
        for t in existing["topic"]:
            sim.add_text(t)
        size = max(1, s.batch_sizes.get(exercise_type, 10))
        for start in range(0, len(lessons), size):
            chunk = list(lessons[start : start + size])

            def fn(ls):
                return gen.generate_exercises(
                    self.gen_client,
                    exercise_type,
                    self.language,
                    self.level,
                    self.topic,
                    self.spine,
                    ls,
                    existing=existing["level"],
                    thinking=s.thinking_generation,
                    dedupe_limit=s.dedupe_prompt_limit,
                    on_record=self.stats.record(f"generate_{exercise_type}"),
                    temperature=s.temperatures.get(exercise_type),
                )

            items = gen.generate_with_fallback(fn, chunk)
            got = {it["lesson_number"] for it in items}
            for l in chunk:
                if l["lesson_number"] not in got:
                    self._fail(
                        exercise_type,
                        {
                            "lesson_number": l["lesson_number"],
                            "stage": "generation",
                            "issues": ["no valid structured output from the model"],
                        },
                        [],
                    )
            accepted = self.process(exercise_type, items, sim, existing["level"])
            entries = [
                {
                    "lesson_number": it["lesson_number"],
                    "item": _public(it),
                    "row": it.get("_row"),
                    "score": it.get("_score"),
                }
                for it in accepted
            ]
            self.accepted[exercise_type].extend(entries)
            if self.write and entries:
                self.store.save_exercises(
                    self.language, self.level, self.topic, exercise_type, entries
                )

    def run(
        self,
        exercise_types: Sequence[str],
        lesson_filter: Optional[Dict[str, Iterable[int]]] = None,
    ) -> List[Dict]:
        self.ensure_spine()
        if not self.spine:
            for et in exercise_types:
                self._fail(
                    et,
                    {
                        "stage": "spine",
                        "issues": ["curriculum spine could not be generated"],
                    },
                    [],
                )
            return self.failures
        for et in exercise_types:
            if lesson_filter is not None and et not in lesson_filter:
                continue
            todo = self._todo(et, None if lesson_filter is None else lesson_filter[et])
            if et == "pairs":
                self.make_pairs(todo)
            else:
                self.produce(et, todo)
        return self.failures
