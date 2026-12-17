# -*- coding: utf-8 -*-
"""
Batched, curriculum-first exercise generation.

Per (language, level, topic) "unit":

1. ``generate_spine`` -- one call (or a few, for large units) producing the
   unit's curriculum: N lessons, each with a title, situation, grammar focus
   and its vocabulary (lemma, article/gender, plural, Ukrainian stress +
   transliteration + case government, gloss, example sentence).
2. ``generate_exercises`` -- per exercise type, one call producing the
   exercises for a batch of lessons, all grounded in the spine.
3. ``repair_items`` -- regenerate only the rejected items, feeding the
   rejection reasons back to the model.

Pairs exercises are not generated separately: a lesson's pairs exercise is its
(validated) vocabulary list.

If a batch call fails to produce valid output it is retried by
``generate_with_fallback`` at half the batch size, down to single lessons.
"""

import logging
from typing import Callable, Dict, List, Optional, Sequence

from generation.core import prompts
from generation.core.llm_client import CallRecord, LLMClient
from generation.models.curriculum_models import (
    all_types_batch_model,
    exercise_batch_model,
    spine_model,
    vocab_batch_model,
)

Record = Callable[[CallRecord], None]

# Output-token budget per item (generous: ~2-3x the observed mean), so a
# degenerate generation (e.g. whitespace loops under constrained decoding)
# is cut off early instead of running to the server's max_tokens.
TOKENS_PER_ITEM = {
    "vocabulary": 350,  # one vocabulary item (repair)
    "lesson": 2200,  # one spine lesson incl. 6 vocabulary items (+350 per extra item)
    "conversations": 1600,
    "translations": 450,
    "fill_in_blank": 900,
}
THINKING_BUDGET = 12000


def token_budget(kind: str, n: int, thinking: bool, cap: Optional[int] = None) -> int:
    budget = 800 + TOKENS_PER_ITEM[kind] * n + (THINKING_BUDGET if thinking else 0)
    return min(budget, cap) if cap else budget


def _context_prefix(
    language: str,
    level: str,
    topic: str,
    spine: Optional[Sequence[Dict]] = None,
    existing: Optional[Sequence[str]] = None,
    existing_label: str = "",
    dedupe_limit: Optional[int] = None,
) -> str:
    """Shared, cache-friendly prefix: level -> topic -> spine -> dedupe list."""
    text = prompts.level_block(language, level) + prompts.topic_block(topic)
    if spine:
        text += prompts.render_spine(spine, language)
    if existing:
        text += prompts.render_existing(existing_label, existing, dedupe_limit)
    return text


def _call(
    client: LLMClient,
    schema,
    user_prompt: str,
    thinking: bool,
    on_record: Optional[Record],
    max_tokens: Optional[int] = None,
    temperature: Optional[float] = None,
):
    rec = CallRecord(schema.__name__, thinking)
    result = client.generate(
        schema,
        system_prompt=prompts.SYSTEM_PROMPT,
        user_prompt=user_prompt,
        thinking=thinking,
        max_tokens=max_tokens,
        temperature=temperature,
        record=rec,
    )
    if on_record:
        on_record(rec)
    return result


def generate_spine(
    client: LLMClient,
    language: str,
    level: str,
    topic: str,
    lesson_numbers: Sequence[int],
    total_lessons: int,
    vocab_per_lesson: int,
    *,
    previous_lessons: Sequence[Dict] = (),
    existing_vocab: Sequence[str] = (),
    thinking: bool = False,
    dedupe_limit: Optional[int] = None,
    on_record: Optional[Record] = None,
    temperature: Optional[float] = None,
) -> Optional[List[Dict]]:
    """Generate lessons ``lesson_numbers`` of a unit's curriculum."""
    schema = spine_model(language, len(lesson_numbers), vocab_per_lesson)
    prompt = _context_prefix(
        language,
        level,
        topic,
        previous_lessons or None,
        existing_vocab,
        "vocabulary",
        dedupe_limit,
    )
    if previous_lessons:
        prompt += "\n(The lessons above are already written; continue the sequence.)\n"
    prompt += prompts.spine_task_block(lesson_numbers, vocab_per_lesson, total_lessons)
    budget = token_budget(
        "lesson", len(lesson_numbers), thinking, client.settings.max_tokens
    )
    budget = min(
        budget
        + TOKENS_PER_ITEM["vocabulary"]
        * max(0, vocab_per_lesson - 6)
        * len(lesson_numbers),
        client.settings.max_tokens or 10**9,
    )
    result = _call(
        client,
        schema,
        prompt,
        thinking,
        on_record,
        max_tokens=budget,
        temperature=temperature,
    )
    if result is None:
        return None
    lessons = [l.model_dump() for l in result.lessons]
    for lesson, n in zip(lessons, lesson_numbers):
        lesson["lesson_number"] = n
    return lessons


def generate_lesson_vocab(
    client: LLMClient,
    language: str,
    level: str,
    topic: str,
    spine: Sequence[Dict],
    lesson: Dict,
    n: int,
    have: Sequence[Dict] = (),
    *,
    existing_vocab: Sequence[str] = (),
    thinking: bool = False,
    dedupe_limit: Optional[int] = None,
    on_record: Optional[Record] = None,
    temperature: Optional[float] = None,
) -> Optional[List[Dict]]:
    """``n`` new vocabulary items for one existing lesson (top-up / fresh replacement)."""
    schema = vocab_batch_model(language, n)
    prompt = _context_prefix(
        language, level, topic, spine, existing_vocab, "vocabulary", dedupe_limit
    )
    prompt += prompts.vocab_topup_block(lesson, n, have)
    budget = token_budget("vocabulary", n, thinking, client.settings.max_tokens)
    result = _call(
        client,
        schema,
        prompt,
        thinking,
        on_record,
        max_tokens=budget,
        temperature=temperature,
    )
    if result is None:
        return None
    items = [i.model_dump() for i in result.items]
    for item in items:
        item["lesson_number"] = lesson["lesson_number"]
    return items


def generate_exercises(
    client: LLMClient,
    exercise_type: str,
    language: str,
    level: str,
    topic: str,
    spine: Sequence[Dict],
    lessons: Sequence[Dict],
    *,
    existing: Sequence[str] = (),
    thinking: bool = False,
    dedupe_limit: Optional[int] = None,
    on_record: Optional[Record] = None,
    temperature: Optional[float] = None,
) -> Optional[List[Dict]]:
    """One call -> one exercise of ``exercise_type`` per lesson in ``lessons``."""
    schema = exercise_batch_model(exercise_type, len(lessons))
    prompt = _context_prefix(
        language,
        level,
        topic,
        spine,
        existing,
        exercise_type.replace("_", " "),
        dedupe_limit,
    )
    prompt += prompts.lessons_task_block(exercise_type, lessons)
    budget = token_budget(
        exercise_type, len(lessons), thinking, client.settings.max_tokens
    )
    result = _call(
        client,
        schema,
        prompt,
        thinking,
        on_record,
        max_tokens=budget,
        temperature=temperature,
    )
    if result is None:
        return None
    items = [i.model_dump() for i in result.items]
    for item, lesson in zip(items, lessons):
        item["lesson_number"] = lesson["lesson_number"]
    return items


def generate_all_types(
    client: LLMClient,
    language: str,
    level: str,
    topic: str,
    spine: Sequence[Dict],
    lessons: Sequence[Dict],
    *,
    existing: Sequence[str] = (),
    thinking: bool = False,
    dedupe_limit: Optional[int] = None,
    on_record: Optional[Record] = None,
) -> Optional[Dict[str, List[Dict]]]:
    """One call -> conversations + translations + fill-in-blanks for all ``lessons``."""
    schema = all_types_batch_model(len(lessons))
    prompt = _context_prefix(
        language, level, topic, spine, existing, "all types", dedupe_limit
    )
    prompt += prompts.all_types_task_block(lessons)
    per = sum(
        TOKENS_PER_ITEM[k] for k in ("conversations", "translations", "fill_in_blank")
    )
    budget = min(
        800 + per * len(lessons) + (THINKING_BUDGET if thinking else 0),
        client.settings.max_tokens,
    )
    result = _call(client, schema, prompt, thinking, on_record, max_tokens=budget)
    if result is None:
        return None
    out = {}
    for key in ("conversations", "translations", "fill_in_blank"):
        items = [i.model_dump() for i in getattr(result, key)]
        for item, lesson in zip(items, lessons):
            item["lesson_number"] = lesson["lesson_number"]
        out[key] = items
    return out


def repair_items(
    client: LLMClient,
    exercise_type: str,
    language: str,
    level: str,
    topic: str,
    spine: Sequence[Dict],
    failed: Sequence[Dict],
    *,
    existing: Sequence[str] = (),
    thinking: bool = False,
    dedupe_limit: Optional[int] = None,
    on_record: Optional[Record] = None,
) -> Optional[List[Dict]]:
    """Regenerate rejected items with their issues as feedback.

    ``failed``: [{"item": dict, "issues": [str], "lesson_number": int}]. Returns
    replacement items in the same order (lesson_number preserved).
    """
    if exercise_type == "vocabulary":
        schema = vocab_batch_model(language, len(failed))
        label = "vocabulary"
    else:
        schema = exercise_batch_model(exercise_type, len(failed))
        label = exercise_type.replace("_", " ")
    prompt = _context_prefix(
        language, level, topic, spine, existing, label, dedupe_limit
    )
    prompt += prompts.repair_block(exercise_type, failed)
    budget = token_budget(
        exercise_type, len(failed), thinking, client.settings.max_tokens
    )
    result = _call(client, schema, prompt, thinking, on_record, max_tokens=budget)
    if result is None:
        return None
    items = [i.model_dump() for i in result.items]
    for item, f in zip(items, failed):
        item["lesson_number"] = f["lesson_number"]
    return items


def generate_with_fallback(
    fn: Callable[[Sequence], Optional[List]], units: Sequence, min_size: int = 1
) -> List:
    """Call ``fn(units)``; if it fails, retry on halves (down to ``min_size``).

    Returns a flat list of results for the units that could be generated.
    """
    result = fn(units)
    if result is not None:
        return list(result)
    if len(units) <= min_size:
        logging.warning(
            "Generation failed for a batch of %d; giving up on it", len(units)
        )
        return []
    mid = len(units) // 2
    logging.info(
        "Batch of %d failed; retrying as %d + %d", len(units), mid, len(units) - mid
    )
    return generate_with_fallback(fn, units[:mid], min_size) + generate_with_fallback(
        fn, units[mid:], min_size
    )
