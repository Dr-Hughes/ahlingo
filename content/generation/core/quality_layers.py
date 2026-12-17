# -*- coding: utf-8 -*-
"""
Model-independent quality layers used by ``UnitPipeline`` between the
deterministic checks and the (same-model) LLM validation:

1. Dictionary grounding of vocabulary (``generation/utils/dictionary.py``):
   stressed form / gender / plural / genitive note from English Wiktionary;
   fields that now come from the dictionary are protected from the LLM
   validator's "stress/case note doubtful" flags.
2. LanguageTool grammar/spelling (``generation/utils/grammar_check.py``) on the
   target-language text of every item; matches become repair issues.

Both are configured in ``generation_settings.dictionary`` /
``generation_settings.languagetool`` and degrade to no-ops (with a warning)
if the index / LanguageTool is unavailable.
"""

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from generation.utils.dictionary import DEFAULT_INDEX_DIR, Dictionary, get_dictionary
from generation.utils.grammar_check import (
    GrammarChecker,
    GrammarSettings,
    get_grammar_checker,
)

log = logging.getLogger(__name__)

# Fallback when the store has no languages.code yet (same table as content_store).
FALLBACK_CODES = {
    "French": "fr",
    "Ukrainian": "uk",
    "Spanish": "es",
    "German": "de",
    "Italian": "it",
    "Portuguese": "pt",
    "English": "en",
}


@dataclass
class DictionarySettings:
    enabled: bool = False
    index_dir: str = DEFAULT_INDEX_DIR
    # unknown single words are spell-checked with LanguageTool (if enabled)
    spellcheck_unknown: bool = True

    @classmethod
    def from_config(cls, cfg: Optional[Any]) -> "DictionarySettings":
        s = cls()
        if cfg is None:
            return s
        if isinstance(cfg, bool):
            s.enabled = cfg
            return s
        for key in ("enabled", "index_dir", "spellcheck_unknown"):
            if cfg.get(key) is not None:
                setattr(s, key, cfg[key])
        return s


def language_code(language: str, store=None) -> Optional[str]:
    """languages.code from the DB if present, else the built-in fallback."""
    if store is not None:
        try:
            with store.lock:
                row = store.conn.execute(
                    "SELECT code FROM languages WHERE language = ?", (language,)
                ).fetchone()
            if row and row[0]:
                return row[0]
        except Exception:  # older schema without the column
            pass
    return FALLBACK_CODES.get(language)


class QualityLayers:
    def __init__(
        self,
        language: str,
        dict_settings: DictionarySettings,
        grammar_settings: GrammarSettings,
        store=None,
        stats=None,
    ):
        self.language = language
        self.code = language_code(language, store)
        self.stats = stats
        self.dict_settings = dict_settings
        self.dictionary: Optional[Dictionary] = (
            get_dictionary(self.code, dict_settings.index_dir)
            if dict_settings.enabled
            else None
        )
        self.grammar: Optional[GrammarChecker] = get_grammar_checker(grammar_settings)

    def _inc(self, key: str, n: int = 1):
        if self.stats is not None:
            self.stats.inc(key, n)

    # ------------------------------------------------------------ vocabulary
    def enrich_vocab(self, item: Dict) -> List[str]:
        """Dictionary-enrich one vocabulary item in place. Returns issues (only
        for words that are neither in the dictionary nor known to LanguageTool's speller).
        """
        if self.dictionary is None:
            return []
        res = self.dictionary.enrich(item)
        if not res.found:
            self._inc("vocabulary.dict_not_found")
            display = (item.get("display_form") or "").strip()
            if (
                self.dict_settings.spellcheck_unknown
                and self.grammar is not None
                and display
                and " " not in display
            ):
                matches = [
                    m
                    for m in self.grammar.check_text(display, self.code, "display_form")
                    if "SPELL" in m.rule_id
                    or "MORFOLOGIK" in m.rule_id
                    or m.category == "TYPOS"
                ]
                if matches:
                    self._inc("vocabulary.dict_unknown_misspelled")
                    sugg = matches[0].replacements[:3]
                    return [
                        f"display_form '{display}' is not in the dictionary and LanguageTool does not "
                        f"know it ({matches[0].message}"
                        + (f"; did you mean: {', '.join(sugg)}" if sugg else "")
                        + "); use a real, standard word"
                    ]
            return []
        self._inc("vocabulary.dict_found")
        self._inc(
            "vocabulary.dict_verified"
            if res.verified
            else "vocabulary.dict_gloss_mismatch"
        )
        for f in res.changes:
            self._inc(f"vocabulary.dict_corrected_{f}")
        return []

    @staticmethod
    def protected(item: Dict, field_name: str) -> bool:
        """True if ``field_name`` of a vocabulary item was taken/verified from the dictionary."""
        return field_name in (item.get("_dict_fields") or [])

    # ------------------------------------------------------------ grammar
    def grammar_issues(self, exercise_type: str, item: Dict) -> List[str]:
        if self.grammar is None or not self.code:
            return []
        issues = self.grammar.item_issues(exercise_type, item, self.code)
        if self.grammar.available:
            self._inc(f"{exercise_type}.grammar_checked")
        return issues
