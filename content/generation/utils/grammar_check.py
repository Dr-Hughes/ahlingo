# -*- coding: utf-8 -*-
"""
LanguageTool grammar/spelling check for target-language text (local, offline).

Runs after the deterministic checks (checks.py) and before LLM validation, so
the repair turn gets concrete, rule-based feedback that the same-model
validator tends to miss. Uses ``language_tool_python`` (which runs the
LanguageTool server jar locally; needs Java >= 17).

Everything is driven by ``generation_settings.languagetool`` (see
``GrammarSettings``); the language code comes from ``languages.code`` mapped
through ``language_map`` (e.g. uk -> uk-UA, de -> de-DE so that spelling is on).

If LanguageTool cannot start (no Java, no network for the first download, ...)
a warning is logged once and the stage is skipped.

False-positive control:
* Ukrainian stress marks (U+0301) are stripped before checking.
* Rule categories that are about style/typography are disabled
  (``disabled_categories``), plus individual noisy rules (``disabled_rules``,
  global or per language).
* Spelling matches on proper names are ignored: words in ``ignore_words``,
  speaker names of the conversation, and capitalised words that are not at a
  sentence start.
"""

import logging
import re
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

log = logging.getLogger(__name__)

STRESS = "́"

DEFAULT_LANGUAGE_MAP = {"uk": "uk-UA", "de": "de-DE", "pt": "pt-PT", "en": "en-US"}
# Categories that judge style or typography rather than correctness.
DEFAULT_DISABLED_CATEGORIES = [
    "TYPOGRAPHY",
    "STYLE",
    "REDUNDANCY",
    "PLAIN_ENGLISH",
    "COLLOQUIALISMS",
    "REPETITIONS_STYLE",
    "REPETITIONS",
    "CAT_TYPOGRAPHIE",
    "CAT_REGLES_DE_BASE_STYLE",
    "CAT_ELEGANCE",
    "SEMANTICS",
    "PUNCTUATION",
    "PONCTUATION_VIRGULE",
    "CAT_PLEONASMES",
]
# Individual rules that are noise for short learner sentences.
DEFAULT_DISABLED_RULES = [
    "WHITESPACE_RULE",
    "UPPERCASE_SENTENCE_START",
    "COMMA_PARENTHESIS_WHITESPACE",
    "DOUBLE_PUNCTUATION",
    "UNPAIRED_BRACKETS",
    "EN_QUOTES",
    "DASH_RULE",
    "FRENCH_WHITESPACE",
    "FR_SPLIT_WORDS_HYPHEN",
    "APOS_TYP",
    "POINT_VIRGULE_TYPO",
    "ESPACE_ENTRE_VIRGULE_ET_CHIFFRE",
    "TOO_LONG_SENTENCE",
    "FRENCH_WORD_REPEAT_RULE",
    "FRENCH_WORD_REPEAT_BEGINNING_RULE",
    "UK_SIMPLE_REPLACE_SOFT",
    "UK_MIXED_ALPHABETS",
]
# Per language (key = languages.code). Chosen from a hand review of ~2,200
# matches on generated content (see CONTENT_GENERATION.md): these fired
# mostly on correct text.
DEFAULT_DISABLED_RULES_BY_LANGUAGE = {
    "fr": [
        # register: natural spoken French in dialogues ("Tu habites où ?", "C'est pas grave")
        "POSER_UNE_QUESTION",
        "IL_Y_A_IL",
        "C_EST_QUOI",
        "BARBARISME_TU",
        "QUOI_FAIRE",
        "P_V_PAS",
        "NE_VERBE_RIEN",
        "CONSTRUCTION_DANS_LES_EXPRESSIONS",
        "NEGATION_PERSONNE",
        # false positives on correct text
        "WRONG_ETRE_VPPA",  # "C'est dix euros."
        "ACCORD_SUJET_VERBE",  # "Le car coûte...", imperative "dors bien"
        "A_OU_EN_MOYEN_DE_TRANSPORT",  # en/à + vehicle (both in use)
        "A_INFINITIF",  # "cuit à point"
        "NORD_SUD",  # "terminal Sud" (proper name)
        "A_A_ACCENT2",  # "a droit à", "a du retard"
        "AUX_ETRE_VCONJ",
        "QUE_AVOIR",
        "VPPA_SUJET_INVERSE",
        "ACCORD_V_PPA",
        "DUPLICATE_DETERMINER",
        "AGREEMENT_PARTICULAR",
        "POSER_PROBLEME",
        "OU",
        # style advice
        "PLACE_ADJ",
        "VOIR_REGARDER",
        "HEURE_DE_TEMPS",
        "DESCENDRE_EN_BAS",
        "RESERVER_A_LAVANCE",
    ],
    "uk": [
        "UK_VERB_NOUN_INFLECTION_AGREEMENT",  # "поп'ємо каву", "Бажаєте ще булочку"
        # purist style advice on standard words
        "HRECKY_HORIKH",
        "JAK_PRYINIATO",
        "za_rahunok",
        "PO_VS_NO_PREP",
        "DAVAITE_VERB",
    ],
}
# Matches whose flagged text starts with one of these (lower case) are ignored,
# whatever the rule: standard words that word-list rules treat as errors.
DEFAULT_IGNORE_SPANS_BY_LANGUAGE = {
    "uk": ["доставк", "схоже", "непереносим", "непрацююч"],
}


@dataclass
class GrammarSettings:
    enabled: bool = True
    language_map: Dict[str, str] = field(
        default_factory=lambda: dict(DEFAULT_LANGUAGE_MAP)
    )
    disabled_categories: List[str] = field(
        default_factory=lambda: list(DEFAULT_DISABLED_CATEGORIES)
    )
    disabled_rules: List[str] = field(
        default_factory=lambda: list(DEFAULT_DISABLED_RULES)
    )
    disabled_rules_by_language: Dict[str, List[str]] = field(
        default_factory=lambda: {
            k: list(v) for k, v in DEFAULT_DISABLED_RULES_BY_LANGUAGE.items()
        }
    )
    ignore_spans_by_language: Dict[str, List[str]] = field(
        default_factory=lambda: {
            k: list(v) for k, v in DEFAULT_IGNORE_SPANS_BY_LANGUAGE.items()
        }
    )
    ignore_words: List[str] = field(default_factory=list)
    ignore_capitalized: bool = True
    check_vocab_display_form: bool = False
    max_issues_per_item: int = 5

    @classmethod
    def from_config(cls, cfg: Optional[Dict[str, Any]]) -> "GrammarSettings":
        s = cls()
        if cfg is None:
            return s
        if isinstance(cfg, bool):
            s.enabled = cfg
            return s
        for key in (
            "enabled",
            "ignore_capitalized",
            "check_vocab_display_form",
            "max_issues_per_item",
        ):
            if cfg.get(key) is not None:
                setattr(s, key, cfg[key])
        if cfg.get("language_map"):
            s.language_map.update(
                {k: v for k, v in cfg["language_map"].items() if k != "comment"}
            )
        for key in ("disabled_categories", "disabled_rules", "ignore_words"):
            if cfg.get(key) is not None:
                setattr(s, key, list(cfg[key]))
        for key in ("extra_disabled_rules", "extra_disabled_categories"):
            target = "disabled_rules" if "rules" in key else "disabled_categories"
            getattr(s, target).extend(cfg.get(key) or [])
        # per-language lists EXTEND the defaults
        for key in ("disabled_rules_by_language", "ignore_spans_by_language"):
            for lang, extra in (cfg.get(key) or {}).items():
                if lang != "comment":
                    getattr(s, key).setdefault(lang, []).extend(extra)
        return s


@dataclass
class Match:
    rule_id: str
    category: str
    message: str
    text: str  # the flagged span
    context: str
    replacements: List[str]
    field: str = ""

    def issue(self) -> str:
        sugg = (
            f" (suggestion: {', '.join(self.replacements[:3])})"
            if self.replacements
            else ""
        )
        return f"LanguageTool {self.rule_id} in {self.field}: '{self.text}' -- {self.message}{sugg}"


def _strip_stress(text: str) -> str:
    return (text or "").replace(STRESS, "")


_SENT_END = re.compile(r"[.!?…:;«»\"“”—–-]\s*$")


def _at_sentence_start(text: str, offset: int) -> bool:
    before = text[:offset].rstrip()
    return not before or bool(_SENT_END.search(before))


class GrammarChecker:
    """One local LanguageTool server, shared by all worker threads (calls are serialised)."""

    def __init__(self, settings: GrammarSettings):
        self.s = settings
        self._lock = threading.Lock()
        self._tool = None
        self._failed = False
        self._lt_lang: Optional[str] = None
        self._unsupported: Set[str] = set()

    # ------------------------------------------------------------ lifecycle
    def _ensure(self, lt_lang: str) -> bool:
        if self._failed:
            return False
        if self._tool is None:
            try:
                import language_tool_python  # noqa: WPS433 (optional dependency)

                self._tool = language_tool_python.LanguageTool(lt_lang)
                self._lt_lang = lt_lang
            except Exception as exc:  # no Java, download failed, ...
                log.warning("LanguageTool unavailable (%s); grammar check skipped", exc)
                print(
                    f"WARNING: LanguageTool unavailable ({exc}); grammar check skipped"
                )
                self._failed = True
                return False
        if self._lt_lang != lt_lang:
            try:
                self._tool.language = lt_lang
                self._lt_lang = lt_lang
            except Exception as exc:
                log.warning(
                    "LanguageTool has no language '%s' (%s); skipping it", lt_lang, exc
                )
                self._unsupported.add(lt_lang)
                return False
        self._tool.disabled_rules = set(self.s.disabled_rules) | set(
            self.s.disabled_rules_by_language.get(lt_lang.split("-")[0], [])
        )
        self._tool.disabled_categories = set(self.s.disabled_categories)
        return True

    def close(self):
        with self._lock:
            if self._tool is not None:
                try:
                    self._tool.close()
                except Exception:
                    pass
                self._tool = None

    @property
    def available(self) -> bool:
        return not self._failed

    def lt_language(self, lang_code: Optional[str]) -> Optional[str]:
        if not lang_code:
            return None
        return self.s.language_map.get(lang_code, lang_code)

    # ------------------------------------------------------------ checking
    def check_text(
        self,
        text: str,
        lang_code: str,
        field_name: str = "",
        ignore: Iterable[str] = (),
    ) -> List[Match]:
        return self.check_texts([(field_name, text)], lang_code, ignore)

    def check_texts(
        self,
        texts: Sequence[Tuple[str, str]],
        lang_code: str,
        ignore: Iterable[str] = (),
    ) -> List[Match]:
        """Check several (field, text) pairs in ONE LanguageTool request.

        Texts are joined as separate paragraphs; match offsets are mapped back
        to the field they fall in (a request costs ~0.1-0.5 s, so this matters
        for conversations)."""
        texts = [(f, _strip_stress(t)) for f, t in texts if t and t.strip()]
        if not self.s.enabled or not texts:
            return []
        lt_lang = self.lt_language(lang_code)
        if not lt_lang or lt_lang in self._unsupported:
            return []
        sep = "\n\n"
        joined = sep.join(t for _, t in texts)
        starts, pos = [], 0
        for _, t in texts:
            starts.append(pos)
            pos += len(t) + len(sep)
        with self._lock:
            if not self._ensure(lt_lang):
                return []
            try:
                raw = self._tool.check(joined)
            except Exception as exc:
                log.warning("LanguageTool check failed (%s); skipping this text", exc)
                return []
        ignore_set = {w.lower() for w in list(ignore) + list(self.s.ignore_words) if w}
        lang_rules = set(self.s.disabled_rules_by_language.get(lang_code, []))
        ignore_spans = tuple(self.s.ignore_spans_by_language.get(lang_code, []))
        out = []
        for m in raw:
            if (
                m.rule_id in self.s.disabled_rules
                or m.rule_id in lang_rules
                or (m.category or "") in self.s.disabled_categories
            ):
                continue
            k = max(i for i, st in enumerate(starts) if st <= m.offset)
            field_name, clean = texts[k]
            offset = m.offset - starts[k]
            if offset + m.error_length > len(clean):
                continue  # spans the paragraph separator
            span = clean[offset : offset + m.error_length]
            if ignore_spans and span.lower().startswith(ignore_spans):
                continue
            is_spelling = (
                (getattr(m, "rule_issue_type", "") == "misspelling")
                or "SPELL" in m.rule_id
                or "MORFOLOGIK" in m.rule_id
                or (m.category or "") in ("TYPOS",)
            )
            if is_spelling:
                if span.lower() in ignore_set or any(
                    p.lower() in ignore_set for p in span.split()
                ):
                    continue
                if (
                    self.s.ignore_capitalized
                    and span[:1].isupper()
                    and not _at_sentence_start(clean, offset)
                ):
                    continue
            out.append(
                Match(
                    m.rule_id,
                    m.category or "",
                    m.message,
                    span,
                    m.context,
                    list(m.replacements or [])[:5],
                    field_name,
                )
            )
        return out

    def item_texts(self, exercise_type: str, item: Dict) -> List[Tuple[str, str]]:
        """(field, target-language text) pairs to check for one generated item."""
        if exercise_type == "conversations":
            return [
                (f"turn {n} message", t.get("message", ""))
                for n, t in enumerate(item.get("turns") or [], 1)
            ]
        if exercise_type == "translations":
            return [("target", item.get("target", ""))]
        if exercise_type == "fill_in_blank":
            full = item.get("full_sentence") or (item.get("sentence") or "").replace(
                "_", item.get("correct_answer", ""), 1
            )
            return [("full_sentence", full)]
        if exercise_type == "vocabulary":
            out = [("example_sentence", item.get("example_sentence", ""))]
            if self.s.check_vocab_display_form:
                out.append(("display_form", item.get("display_form", "")))
            return out
        return []

    def item_matches(
        self, exercise_type: str, item: Dict, lang_code: str
    ) -> List[Match]:
        ignore: List[str] = []
        if exercise_type == "conversations":
            ignore = [t.get("speaker", "") for t in item.get("turns") or []]
        return self.check_texts(self.item_texts(exercise_type, item), lang_code, ignore)

    def item_issues(self, exercise_type: str, item: Dict, lang_code: str) -> List[str]:
        """Issue strings for the repair turn (empty = clean or LanguageTool unavailable)."""
        ms = self.item_matches(exercise_type, item, lang_code)
        return [m.issue() for m in ms[: self.s.max_issues_per_item]]


_CHECKERS: Dict[Tuple, GrammarChecker] = {}
_CHECKERS_LOCK = threading.Lock()


def get_grammar_checker(settings: GrammarSettings) -> Optional[GrammarChecker]:
    """Shared checker per settings (None when disabled)."""
    if not settings.enabled:
        return None
    key = (
        tuple(sorted(settings.language_map.items())),
        tuple(settings.disabled_categories),
        tuple(settings.disabled_rules),
        tuple(
            sorted(
                (k, tuple(v)) for k, v in settings.disabled_rules_by_language.items()
            )
        ),
        tuple(
            sorted((k, tuple(v)) for k, v in settings.ignore_spans_by_language.items())
        ),
        tuple(settings.ignore_words),
        settings.ignore_capitalized,
        settings.check_vocab_display_form,
        settings.max_issues_per_item,
    )
    with _CHECKERS_LOCK:
        if key not in _CHECKERS:
            _CHECKERS[key] = GrammarChecker(settings)
        return _CHECKERS[key]
