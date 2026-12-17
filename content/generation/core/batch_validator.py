# -*- coding: utf-8 -*-
"""
Batched LLM validation: one call reviews a whole set of items and returns a
per-item verdict (score, acceptable, issues; fill-in-blank also unambiguous).

Thinking is ON by default for validation (reviewing benefits from reasoning;
generation does not need it). If a batch call fails it is retried at half
size; items that still get no verdict are reported as validation errors (not
as content failures).
"""

import logging
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence

from generation.core import prompts
from generation.core.llm_client import CallRecord, LLMClient
from generation.models.curriculum_models import verdict_batch_model


@dataclass
class Verdict:
    passed: bool
    score: Optional[int]
    issues: List[str] = field(default_factory=list)
    error: bool = False  # True -> validator produced no verdict
    flags: Dict[str, bool] = field(default_factory=dict)  # e.g. stress_correct


def validate_batch(
    client: LLMClient,
    exercise_type: str,
    language: str,
    level: str,
    topic: str,
    items: Sequence[Dict],
    *,
    threshold: int = 6,
    require_unambiguous: bool = True,
    thinking: bool = True,
    batch_size: int = 10,
    max_tokens: Optional[int] = None,
    on_record: Optional[Callable[[CallRecord], None]] = None,
) -> List[Verdict]:
    """Validate ``items`` (generator dicts); returns one Verdict per item, in order."""
    verdicts: List[Optional[Verdict]] = [None] * len(items)

    def run(indices: List[int]):
        rendered = [
            prompts.render_item_for_validation(exercise_type, items[i], language)
            for i in indices
        ]
        schema = verdict_batch_model(exercise_type, len(indices), language)
        rec = CallRecord(schema.__name__, thinking)
        result = client.generate(
            schema,
            system_prompt=prompts.VALIDATOR_SYSTEM_PROMPT,
            user_prompt=prompts.validation_user_prompt(
                exercise_type, language, level, topic, rendered
            ),
            thinking=thinking,
            max_tokens=min(
                max_tokens or 10**9,
                (12000 if thinking else 800) + 500 * len(indices),
            ),
            max_retries=1,
            record=rec,
        )
        if on_record:
            on_record(rec)
        if result is None:
            if len(indices) > 1:
                mid = len(indices) // 2
                run(indices[:mid])
                run(indices[mid:])
            else:
                verdicts[indices[0]] = Verdict(
                    False, None, ["validator returned no verdict"], error=True
                )
            return
        by_index = {v.index: v for v in result.verdicts}
        for pos, i in enumerate(indices, 1):
            v = by_index.get(pos)
            if v is None and pos - 1 < len(result.verdicts):
                v = result.verdicts[pos - 1]
            if v is None:
                verdicts[i] = Verdict(
                    False, None, ["validator returned no verdict"], error=True
                )
                continue
            passed = bool(v.acceptable) and v.score >= threshold
            issues = list(v.issues)
            if (
                exercise_type == "fill_in_blank"
                and require_unambiguous
                and not getattr(v, "unambiguous", True)
            ):
                passed = False
                issues.append("ambiguous: a wrong option could also fit the blank")
            if not passed and not issues:
                issues.append(
                    f"reviewer score {v.score}/10 below threshold {threshold}"
                    if v.score < threshold
                    else f"reviewer marked the item not acceptable (score {v.score}/10) without naming a problem"
                )
            flags = {
                k: bool(getattr(v, k))
                for k in ("stress_correct", "case_note_correct")
                if hasattr(v, k)
            }
            verdicts[i] = Verdict(passed, v.score, issues, flags=flags)

    order = list(range(len(items)))
    for start in range(0, len(order), batch_size):
        run(order[start : start + batch_size])
    return [v for v in verdicts]  # type: ignore[return-value]
