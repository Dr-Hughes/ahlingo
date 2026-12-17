# -*- coding: utf-8 -*-
"""
Deterministic (free, instant) checks run on every generated item BEFORE the
similarity check and BEFORE any LLM validation call.

Every check returns a list of human-readable issue strings; an empty list
means the item passed. The issue strings are fed back verbatim to the model
in the repair turn, so they are phrased as instructions-to-fix.
"""

import re
import unicodedata
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

STRESS = "́"
_LATIN_RE = re.compile(r"[A-Za-zÀ-ɏ]")
_CYRILLIC_RE = re.compile(r"[Ѐ-ӿ]")
_RUSSIAN_ONLY_RE = re.compile(r"[ыэъёЫЭЪЁ]")
_WORD_RE = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)
# Frequent Russian words written only with letters Ukrainian also has (so the
# ы/э/ъ/ё check misses them). Each has a different standard Ukrainian form.
RUSSIAN_WORDS = {
    "отель": "готель",
    "кушать": "їсти",
    "спасибо": "дякую",
    "пожалуйста": "будь ласка",
    "конечно": "звичайно",
    "сейчас": "зараз",
    "хорошо": "добре",
    "что": "що",
    "где": "де",
    "когда": "коли",
    "нет": "ні / немає",
    "сколько": "скільки",
    "здравствуйте": "добрий день",
    "пока": "поки / бувай",
    "можно": "можна",
    "нужно": "потрібно",
    "тоже": "теж",
    "очень": "дуже",
    "только": "тільки",
    "сегодня": "сьогодні",
    "завтрак": "сніданок",
    "обед": "обід",
    "ужин": "вечеря",
    "вкусно": "смачно",
    "почему": "чому",
    "потому": "тому",
    "сдача": "решта",
    "счёт": "рахунок",
    "счет": "рахунок",
    "улица": "вулиця",
    "налево": "ліворуч",
    "направо": "праворуч",
    "прямо": None,
    "остановка": "зупинка",
    "билет": "квиток",
    "поезд": "потяг",
    "самолёт": "літак",
    "самолет": "літак",
    "вокзал": None,
}
RUSSIAN_WORDS = {k: v for k, v in RUSSIAN_WORDS.items() if v}
UKRAINIAN_VOWELS = set("аеєиіїоуюяАЕЄИІЇОУЮЯ")
FRENCH_ARTICLES = ("le ", "la ", "les ", "l'", "l’", "un ", "une ", "des ")

# Length limits (words). Sentence limits get a small tolerance: one or two
# words over is not worth a repair round (it used to fail items at 31/30).
EXAMPLE_MAX_WORDS = 30
NOTE_MAX_WORDS = 80
TRANSLATION_MAX_WORDS = 30
FIB_MAX_WORDS = 25
LENGTH_TOLERANCE = 5
_OPENING = set(' \t\n«"“‘(¿¡—–-')


# --------------------------------------------------------------------------
# Normalisation helpers
# --------------------------------------------------------------------------
def strip_stress(text: str) -> str:
    """Remove combining acute stress marks (Ukrainian) without touching й/ї."""
    return unicodedata.normalize(
        "NFC", unicodedata.normalize("NFC", text).replace(STRESS, "")
    )


def fold(text: str) -> str:
    """Case/accent-insensitive comparison key.

    Latin diacritics are removed (é -> e); Cyrillic letters are kept intact
    (й and ї are letters, not accented и/і), only stress marks are dropped.
    """
    text = unicodedata.normalize("NFD", (text or "").replace(STRESS, ""))
    out = []
    prev_latin = False
    for ch in text:
        if unicodedata.combining(ch):
            if prev_latin:
                continue
            out.append(ch)
            continue
        prev_latin = ch.isascii() and ch.isalpha()
        out.append(ch)
    text = unicodedata.normalize("NFC", "".join(out)).lower()
    text = text.replace("’", "'")
    return re.sub(r"\s+", " ", text).strip()


def words(text: str) -> List[str]:
    return _WORD_RE.findall(fold(text))


def word_count(text: str) -> int:
    return len((text or "").split())


def jaccard(a: Iterable[str], b: Iterable[str]) -> float:
    a, b = set(a), set(b)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


# --------------------------------------------------------------------------
# Script / language checks
# --------------------------------------------------------------------------
# Latin tokens tolerated inside Ukrainian sentences (not in vocabulary forms):
# Wi-Fi and short all-caps acronyms (SMS, USB, PIN, QR, IT ...).
_LATIN_OK_RE = re.compile(r"^(?:[Ww]i-?[Ff]i|[A-Z]{2,5}\d*)$")
_TOKEN_RE = re.compile(r"[^\W\d_]+(?:[-'’][^\W\d_]+)*", re.UNICODE)


def _latin_tokens(text: str, allow_acronyms: bool = True) -> List[str]:
    out = []
    for tok in _TOKEN_RE.findall(text):
        if _LATIN_RE.search(tok) and not (allow_acronyms and _LATIN_OK_RE.match(tok)):
            out.append(tok)
    return list(dict.fromkeys(out))


def _cyrillic_tokens(text: str) -> List[str]:
    return list(
        dict.fromkeys(t for t in _TOKEN_RE.findall(text) if _CYRILLIC_RE.search(t))
    )


def _quote(tokens: Sequence[str], n: int = 4) -> str:
    return ", ".join(f"'{t}'" for t in list(tokens)[:n])


def script_issues(text: str, language: str, field: str) -> List[str]:
    """Target-language text must be in the right script.

    Issues name the offending tokens so a repair turn knows exactly what to change.
    """
    if not text:
        return []
    issues = []
    if language == "Ukrainian":
        latin = _latin_tokens(
            text, allow_acronyms=field not in ("display_form", "lemma")
        )
        if latin:
            mixed = [t for t in latin if _CYRILLIC_RE.search(t)]
            if mixed:
                issues.append(
                    f"{field} has words mixing Latin and Cyrillic letters ({_quote(mixed)}); "
                    "retype them in Cyrillic only"
                )
            pure = [t for t in latin if t not in mixed]
            if pure:
                issues.append(
                    f"{field} contains Latin letters ({_quote(pure)}); Ukrainian must be written in "
                    "Cyrillic only (transcribe names into Cyrillic)"
                )
        if not _CYRILLIC_RE.search(text):
            issues.append(f"{field} is not in Cyrillic script")
        if _RUSSIAN_ONLY_RE.search(text):
            letters = sorted(set(_RUSSIAN_ONLY_RE.findall(text)))
            issues.append(
                f"{field} contains Russian-only letters ({''.join(letters)}); use Ukrainian spelling"
            )
        for w in set(_WORD_RE.findall(strip_stress(text).lower())):
            if w in RUSSIAN_WORDS:
                issues.append(
                    f"{field} uses the Russian word '{w}'; Ukrainian: '{RUSSIAN_WORDS[w]}'"
                )
    elif language in ("English", "French", "Spanish", "German", "Italian"):
        if _CYRILLIC_RE.search(text):
            issues.append(
                f"{field} contains Cyrillic letters ({_quote(_cyrillic_tokens(text))}) but should be {language}"
            )
    return issues


_QUOTED_RE = re.compile(r"'[^']*'|‘[^’]*’|\"[^\"]*\"|“[^”]*”|«[^»]*»")


def english_issues(text: str, field: str, allow_quoted: bool = False) -> List[str]:
    """English text must not contain Cyrillic.

    ``allow_quoted``: target-language words quoted inside an English sentence
    ("orders coffee using 'будь ласка'") and at most two short unquoted
    Cyrillic tokens in a sentence of 8+ English words ("-но/-то forms") are
    fine -- used for summaries, which naturally mention the phrases practised.
    """
    if not text or not text.strip():
        return [f"{field} is empty"]
    if not _CYRILLIC_RE.search(text):
        return []
    if allow_quoted:
        rest = _QUOTED_RE.sub(" ", text)
        cyr = _cyrillic_tokens(rest)
        n_latin = sum(
            1
            for t in _TOKEN_RE.findall(rest)
            if _LATIN_RE.search(t) and not _CYRILLIC_RE.search(t)
        )
        mixed = [t for t in cyr if _LATIN_RE.search(t) and not re.search(r"-", t)]
        if not mixed and (not cyr or (len(cyr) <= 2 and n_latin >= 8)):
            return []
    return [
        f"{field} must be English but contains Cyrillic text ({_quote(_cyrillic_tokens(text))}); "
        "write it in English only, without target-language words or transliterations"
    ]


def empty_field_issues(item: Dict, fields: Sequence[str]) -> List[str]:
    return [f"{f} is empty" for f in fields if not str(item.get(f) or "").strip()]


# --------------------------------------------------------------------------
# Fill in the blank
# --------------------------------------------------------------------------
def _occurrences(sentence: str, answer: str) -> List[int]:
    """Start offsets where ``answer`` occurs as a whole word/phrase (case-insensitive)."""
    hay, needle = sentence.lower(), answer.lower()
    found, start = [], 0
    while needle:
        i = hay.find(needle, start)
        if i < 0:
            break
        before = hay[i - 1] if i > 0 else " "
        after = hay[i + len(needle)] if i + len(needle) < len(hay) else " "
        if not (before.isalnum() or before in "'’") and not (after.isalnum()):
            found.append(i)
        start = i + 1
    return found


def make_blank(
    full_sentence: str, answer: str
) -> Tuple[Optional[str], Optional[int], List[str]]:
    """Replace the answer in the full sentence with a single ``_``.

    Returns (blanked_sentence, blank_position, issues). ``blank_position`` is
    the 0-based index of the whitespace-separated token that contains ``_``
    (matching how the app and the legacy data define it).
    """
    full_sentence = (full_sentence or "").strip()
    answer = (answer or "").strip()
    if "_" in full_sentence:
        return (
            None,
            None,
            [
                "full_sentence must be the complete sentence without any underscore/blank"
            ],
        )
    if not answer:
        return None, None, ["answer is empty"]
    occ = _occurrences(full_sentence, answer)
    if not occ:
        if fold(answer) in fold(full_sentence):
            return (
                None,
                None,
                [
                    f"answer '{answer}' must be a whole word (or words) of full_sentence, "
                    "not part of a word or an elided form like l'eau"
                ],
            )
        return (
            None,
            None,
            [f"answer '{answer}' does not appear verbatim in full_sentence"],
        )
    if len(occ) > 1:
        return (
            None,
            None,
            [
                f"answer '{answer}' occurs {len(occ)} times in full_sentence; it must occur exactly once"
            ],
        )
    i = occ[0]
    before = full_sentence[i - 1] if i > 0 else " "
    if before not in _OPENING:
        return (
            None,
            None,
            [f"answer '{answer}' must start a separate word in full_sentence"],
        )
    blanked = full_sentence[:i] + "_" + full_sentence[i + len(answer) :]
    tokens = blanked.split()
    positions = [n for n, tok in enumerate(tokens) if "_" in tok]
    if blanked.count("_") != 1 or len(positions) != 1:
        return None, None, ["sentence must contain exactly one blank"]
    return blanked, positions[0], []


def fill_in_blank_issues(item: Dict, language: str) -> Tuple[List[str], Optional[Dict]]:
    """Check a FillInBlankItem dict; on success also return the DB-shaped row."""
    issues = empty_field_issues(
        item,
        [
            "full_sentence",
            "answer",
            "distractor_1",
            "distractor_2",
            "translation",
            "explanation",
        ],
    )
    if issues:
        return issues, None
    answer, d1, d2 = item["answer"], item["distractor_1"], item["distractor_2"]
    for name, val in (("answer", answer), ("distractor_1", d1), ("distractor_2", d2)):
        if word_count(val) > 3:
            issues.append(f"{name} '{val}' must be at most 3 words")
        if "_" in val:
            issues.append(f"{name} must not contain underscores")
        issues += script_issues(val, language, name)
    folded = [fold(answer), fold(d1), fold(d2)]
    if len(set(folded)) != 3:
        issues.append(
            "answer, distractor_1 and distractor_2 must all differ (ignoring case and accents)"
        )
    issues += script_issues(item["full_sentence"], language, "full_sentence")
    issues += english_issues(item["translation"], "translation")
    if "_" in item["translation"]:
        issues.append("translation must be a complete English sentence without blanks")
    for f in ("explanation", "why_wrong_1", "why_wrong_2", "grammar_note"):
        if word_count(item.get(f, "")) > NOTE_MAX_WORDS:
            issues.append(
                f"{f} is too long (max ~{NOTE_MAX_WORDS} words): keep it to 1-3 short sentences"
            )
    n_words = word_count(item["full_sentence"])
    if n_words < 4 or n_words > FIB_MAX_WORDS + LENGTH_TOLERANCE:
        issues.append(
            f"full_sentence should be 4-{FIB_MAX_WORDS} words (got {n_words})"
        )
    for name, val in (("distractor_1", d1), ("distractor_2", d2)):
        if fold(val) and _occurrences(item["full_sentence"], val):
            issues.append(
                f"{name} '{val}' already appears in the sentence; choose another"
            )
    blanked, pos, blank_issues = make_blank(item["full_sentence"], answer)
    issues += blank_issues
    if issues:
        return issues, None
    row = {
        "sentence": blanked,
        "correct_answer": answer,
        "incorrect_1": d1,
        "incorrect_2": d2,
        "blank_position": pos,
        "translation": item["translation"],
        "explanation": item.get("explanation", ""),
        "why_wrong_1": item.get("why_wrong_1", ""),
        "why_wrong_2": item.get("why_wrong_2", ""),
    }
    return [], row


# --------------------------------------------------------------------------
# Vocabulary / pairs
# --------------------------------------------------------------------------
def _stress_issues(stressed: str, plain: str) -> List[str]:
    issues = []
    if strip_stress(stressed).lower() != strip_stress(plain).lower():
        issues.append(
            f"stressed '{stressed}' must equal display_form '{plain}' with only U+0301 stress marks added"
        )
        return issues
    for w in stressed.split():
        core = unicodedata.normalize("NFC", w)
        n_vowels = sum(1 for ch in core if ch in UKRAINIAN_VOWELS)
        n_marks = core.count(STRESS)
        # hyphenated compounds (ва́й-фа́й) carry one mark per part
        if any(part.count(STRESS) > 1 for part in core.split("-")):
            issues.append(f"'{w}' has more than one stress mark")
        if n_vowels >= 2 and n_marks == 0 and "-" not in w:
            issues.append(
                f"'{w}' needs a stress mark (U+0301 after the stressed vowel)"
            )
        for idx, ch in enumerate(core):
            if ch == STRESS and (idx == 0 or core[idx - 1] not in UKRAINIAN_VOWELS):
                issues.append(f"stress mark in '{w}' must follow a vowel")
    return issues


def vocab_issues(item: Dict, language: str) -> List[str]:
    issues = empty_field_issues(
        item, ["lemma", "display_form", "english", "example_sentence"]
    )
    if issues:
        return issues
    display = item["display_form"]
    issues += script_issues(display, language, "display_form")
    issues += script_issues(item["lemma"], language, "lemma")
    issues += script_issues(item["example_sentence"], language, "example_sentence")
    issues += english_issues(item["english"], "english")
    ex_tr = item.get("example_translation", "")
    if not ex_tr.strip():
        issues.append("example_translation is empty")
    elif len(_CYRILLIC_RE.findall(ex_tr)) > len(_LATIN_RE.findall(ex_tr)):
        issues.append("example_translation must be an English translation")
    for f in ("example_sentence", "example_translation"):
        if word_count(item.get(f, "")) > EXAMPLE_MAX_WORDS:
            issues.append(
                f"{f} is too long (max {EXAMPLE_MAX_WORDS} words); write one short sentence, no notes"
            )
    if len(item.get("case_government") or "") > 200:
        issues.append("case_government note is too long; keep it terse")
    if word_count(display) > 6:
        issues.append("display_form is too long for a vocabulary card (max 6 words)")
    pos = item.get("part_of_speech")
    if language == "French" and pos == "noun":
        if not fold(display).startswith(tuple(fold(a) for a in FRENCH_ARTICLES)):
            issues.append(
                f"French noun display_form '{display}' must include its article (le/la/l'/les)"
            )
        if item.get("gender") not in ("masculine", "feminine", "plural_only"):
            issues.append("French nouns need gender masculine/feminine")
    if language == "Ukrainian":
        if STRESS in display or STRESS in item["lemma"]:
            issues.append(
                "display_form and lemma must not contain stress marks (use the 'stressed' field)"
            )
        stressed = item.get("stressed") or ""
        if not stressed:
            issues.append("stressed form is empty")
        else:
            issues += _stress_issues(stressed, display)
        if pos == "noun" and item.get("gender") == "none":
            issues.append("Ukrainian nouns need a gender")
    return issues


def pair_set_issues(items: List[Dict], min_pairs: int = 5) -> List[str]:
    issues = []
    if len(items) < min_pairs:
        issues.append(
            f"pairs exercise needs at least {min_pairs} pairs (got {len(items)})"
        )
    eng = [fold(i.get("english", "")) for i in items]
    tgt = [fold(i.get("display_form", "")) for i in items]
    if len(set(eng)) != len(eng):
        issues.append("duplicate English glosses within one pairs exercise")
    if len(set(tgt)) != len(tgt):
        issues.append("duplicate target words within one pairs exercise")
    return issues


# --------------------------------------------------------------------------
# Conversations / translations
# --------------------------------------------------------------------------
def conversation_issues(item: Dict, language: str) -> List[str]:
    issues = empty_field_issues(item, ["summary", "grammar_note"])
    turns = item.get("turns") or []
    if len(turns) < 4:
        issues.append("conversation needs at least 4 turns")
    speakers = [fold(t.get("speaker", "")) for t in turns]
    if any(
        len(sp) <= 2
        or re.match(r"^(speaker|person|customer|waiter|client|serveur|a|b)\b", sp)
        for sp in speakers
    ):
        issues.append(
            "speakers must have real first names typical for the language (not 'A', 'B' or roles)"
        )
    if len(set(speakers)) < 2:
        issues.append("conversation needs at least two different speakers")
    if any(a == b for a, b in zip(speakers, speakers[1:])):
        issues.append("speakers must alternate (the same speaker talks twice in a row)")
    msgs = [fold(t.get("message", "")) for t in turns]
    if len(set(msgs)) != len(msgs):
        issues.append("conversation repeats a message")
    for n, t in enumerate(turns, 1):
        if (
            word_count(t.get("message", "")) > 60
            or word_count(t.get("english", "")) > 70
        ):
            issues.append(f"turn {n} is too long (max ~60 words)")
        if not (t.get("message") or "").strip():
            issues.append(f"turn {n} message is empty")
        issues += script_issues(t.get("message", ""), language, f"turn {n} message")
        issues += english_issues(t.get("english", ""), f"turn {n} english")
        if "_" in (t.get("message") or ""):
            issues.append(f"turn {n} contains an underscore")
    issues += english_issues(item.get("summary", ""), "summary", allow_quoted=True)
    return issues


def translation_issues(item: Dict, language: str) -> List[str]:
    issues = empty_field_issues(item, ["english", "target", "grammar_note"])
    if issues:
        return issues
    issues += english_issues(item["english"], "english")
    issues += script_issues(item["target"], language, "target")
    if fold(item["english"]) == fold(item["target"]):
        issues.append("target is identical to the English sentence")
    n = word_count(item["target"])
    if n < 3 or n > TRANSLATION_MAX_WORDS + LENGTH_TOLERANCE:
        issues.append(
            f"target sentence should be 3-{TRANSLATION_MAX_WORDS} words (got {n})"
        )
    if "_" in item["target"] or "_" in item["english"]:
        issues.append("sentences must not contain underscores")
    return issues


# --------------------------------------------------------------------------
# Similarity / dedupe
# --------------------------------------------------------------------------
def similarity_key(exercise_type: str, item: Dict) -> str:
    """The text used to compare an item against existing items."""
    if exercise_type == "conversations":
        return " ".join(t.get("message", "") for t in item.get("turns", []))
    if exercise_type == "translations":
        return item.get("target", "")
    if exercise_type == "fill_in_blank":
        return item.get("full_sentence") or item.get("sentence", "").replace(
            "_", item.get("correct_answer", "")
        )
    if exercise_type == "vocabulary":
        return item.get("lemma", "")
    raise ValueError(exercise_type)


class SimilarityIndex:
    """In-memory near-duplicate detector for one (language, level, type) scope.

    Sentences/dialogues: exact match on folded text, or word-set Jaccard >=
    threshold. Vocabulary: exact folded-lemma match.
    """

    def __init__(self, exercise_type: str, threshold: float = 0.6):
        self.exercise_type = exercise_type
        self.threshold = threshold
        self._exact: Set[str] = set()
        self._sets: List[Tuple[frozenset, str]] = []

    def __len__(self):
        return len(self._exact)

    def add_text(self, text: str):
        key = fold(text)
        if not key:
            return
        self._exact.add(key)
        if self.exercise_type != "vocabulary":
            self._sets.append((frozenset(words(text)), text))

    def add(self, item: Dict):
        self.add_text(similarity_key(self.exercise_type, item))

    def check_text(self, text: str) -> Optional[str]:
        key = fold(text)
        if key in self._exact:
            return f"exact duplicate of an existing item: '{text[:80]}'"
        if self.exercise_type == "vocabulary":
            return None
        ws = frozenset(words(text))
        if len(ws) < 3:
            return None
        for other, raw in self._sets:
            sim = jaccard(ws, other)
            if sim >= self.threshold:
                return f"too similar ({sim:.0%} word overlap) to existing item: '{raw[:80]}'"
        return None

    def check(self, item: Dict) -> Optional[str]:
        return self.check_text(similarity_key(self.exercise_type, item))


def deterministic_issues(exercise_type: str, item: Dict, language: str) -> List[str]:
    if exercise_type == "conversations":
        return conversation_issues(item, language)
    if exercise_type == "translations":
        return translation_issues(item, language)
    if exercise_type == "fill_in_blank":
        return fill_in_blank_issues(item, language)[0]
    if exercise_type == "vocabulary":
        return vocab_issues(item, language)
    raise ValueError(exercise_type)


# --------------------------------------------------------------------------
# Deterministic auto-fixes (run before the checks; free, no repair round)
# --------------------------------------------------------------------------
# Latin letters that look like Cyrillic ones. Inside an otherwise Cyrillic word
# they are typos from the tokenizer ("зменшiть", "пересеcти") and are swapped.
_HOMOGLYPHS = str.maketrans(
    {
        "a": "а",
        "c": "с",
        "e": "е",
        "i": "і",
        "o": "о",
        "p": "р",
        "x": "х",
        "y": "у",
        "A": "А",
        "B": "В",
        "C": "С",
        "E": "Е",
        "H": "Н",
        "I": "І",
        "K": "К",
        "M": "М",
        "O": "О",
        "P": "Р",
        "T": "Т",
        "X": "Х",
    }
)
_HOMOGLYPH_LATIN = set("aceiopxyABCEHIKMOPTX")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?…])\s+")
_PAREN_RE = re.compile(r"\s*[\(\[][^()\[\]]*[\)\]]")
_SEGMENT_SPLIT_RE = re.compile(r"\s*(?:;|\s[—–]\s|\s-\s|:\s)\s*")
_TRAILING_NOTE_RE = re.compile(r"\s+(?:[—–]|\(lit\.?|\(note|note:|NOTE)\s.*$", re.S)
NOUN_LIKE_POS = ("noun",)
PLURAL_POS = ("noun", "adjective")


def fix_homoglyphs(text: str) -> str:
    """Swap Latin look-alike letters inside Cyrillic words (only when every Latin letter
    of the word has a Cyrillic twin); other text is unchanged."""
    if not text or not _LATIN_RE.search(text) or not _CYRILLIC_RE.search(text):
        return text

    def sub(m):
        tok = m.group(0)
        if _CYRILLIC_RE.search(tok) and _LATIN_RE.search(tok):
            latin = {ch for ch in tok if _LATIN_RE.match(ch)}
            if latin <= _HOMOGLYPH_LATIN:
                return tok.translate(_HOMOGLYPHS)
        return tok

    return _TOKEN_RE.sub(sub, text)


def strip_cyrillic_asides(text: str, segments: bool = True) -> str:
    """Remove target-language asides from an English text.

    'pleased (used in 'дуже приємно' = nice to meet you)' -> 'pleased';
    with ``segments``: 'day; (у) день народження = birthday' -> 'day' (everything
    from the first Cyrillic segment after ';', ' — ', ': ' is dropped).
    Returns the text unchanged if nothing English would remain.
    """
    if not text or not _CYRILLIC_RE.search(text):
        return text
    out = _PAREN_RE.sub(
        lambda m: "" if _CYRILLIC_RE.search(m.group(0)) else m.group(0), text
    )
    if segments and _CYRILLIC_RE.search(out):
        parts = _SEGMENT_SPLIT_RE.split(out)
        keep = []
        for part in parts:
            if _CYRILLIC_RE.search(part):
                break
            keep.append(part)
        out = "; ".join(keep)
    out = re.sub(r"\s+", " ", out).strip(" ,;:—–-")
    if not out or _CYRILLIC_RE.search(out) or not _LATIN_RE.search(out):
        return text
    return out


def trim_sentences(text: str, max_words: int, first_only: bool = False) -> str:
    """Shorten an over-long text at a sentence boundary.

    ``first_only``: keep just the first sentence, minus a trailing ' — note ...'
    (models sometimes append commentary to the last field of a repair). Returns
    the text unchanged if it is within the limit or cannot be cut cleanly.
    """
    if not text or word_count(text) <= max_words:
        return text
    sents = _SENTENCE_SPLIT_RE.split(text.strip())
    if first_only:
        first = _TRAILING_NOTE_RE.sub("", sents[0]).strip()
        return first if first and word_count(first) <= max_words else text
    out: List[str] = []
    for sent in sents:
        if word_count(" ".join(out + [sent])) > max_words:
            break
        out.append(sent)
    return " ".join(out) if out else text


def _set(item: Dict, key: str, value, fixes: List[str], tag: str):
    if value != item.get(key):
        item[key] = value
        fixes.append(tag)


def normalize_vocab(item: Dict, language: str) -> List[str]:
    """Auto-fix a vocabulary item in place; returns the names of the fixes applied.

    * gender only for nouns ('none' otherwise), plural only for nouns/adjectives;
    * French nouns without a gender get it from their article (le/la/un/une);
    * English gloss: target-language asides removed;
    * over-long example sentence/translation cut to their first sentence;
    * Ukrainian: stray stress marks moved out of plain fields, Latin look-alike letters swapped.
    """
    fixes: List[str] = []
    pos = item.get("part_of_speech")
    if language == "Ukrainian":
        normalize_ukrainian_vocab(item)
        for key in ("display_form", "lemma", "stressed", "example_sentence", "plural"):
            if item.get(key):
                _set(item, key, fix_homoglyphs(item[key]), fixes, "homoglyphs")
    if pos and pos not in NOUN_LIKE_POS and item.get("gender") not in (None, "none"):
        _set(item, "gender", "none", fixes, "gender_non_noun")
    if pos and pos not in PLURAL_POS and (item.get("plural") or "").strip():
        _set(item, "plural", "", fixes, "plural_non_noun")
    if (
        language == "French"
        and pos == "noun"
        and item.get("gender") in (None, "none", "neuter")
    ):
        art = fold(item.get("display_form") or "").split(" ")[0]
        g = {
            "le": "masculine",
            "un": "masculine",
            "la": "feminine",
            "une": "feminine",
        }.get(art)
        if g:
            _set(item, "gender", g, fixes, "gender_from_article")
    if item.get("english"):
        _set(
            item,
            "english",
            strip_cyrillic_asides(item["english"]),
            fixes,
            "gloss_asides",
        )
    for key in ("example_sentence", "example_translation"):
        if item.get(key):
            _set(
                item,
                key,
                trim_sentences(item[key], EXAMPLE_MAX_WORDS, first_only=True),
                fixes,
                "trimmed",
            )
    return fixes


def normalize_exercise(exercise_type: str, item: Dict, language: str) -> List[str]:
    """Auto-fix a generated exercise in place; returns the names of the fixes applied."""
    fixes: List[str] = []
    uk = language == "Ukrainian"
    for key in ("grammar_note", "explanation", "why_wrong_1", "why_wrong_2"):
        if item.get(key):
            _set(item, key, trim_sentences(item[key], NOTE_MAX_WORDS), fixes, "trimmed")
    if exercise_type == "conversations":
        turns = item.get("turns") or []
        merged: List[Dict] = []
        for t in turns:
            # Same speaker twice in a row: one turn split in two -> merge it back.
            if (
                merged
                and fold(t.get("speaker", "")) == fold(merged[-1].get("speaker", ""))
                and fold(t.get("speaker", ""))
            ):
                prev = merged[-1]
                prev["message"] = (
                    f"{prev.get('message', '').strip()} {t.get('message', '').strip()}".strip()
                )
                prev["english"] = (
                    f"{prev.get('english', '').strip()} {t.get('english', '').strip()}".strip()
                )
                continue
            merged.append(dict(t))
        if len(merged) != len(turns) and len(merged) >= 4:
            item["turns"] = merged
            fixes.append("turns_merged")
        for t in item.get("turns") or []:
            if uk and t.get("message"):
                _set(t, "message", fix_homoglyphs(t["message"]), fixes, "homoglyphs")
            if t.get("english"):
                _set(
                    t,
                    "english",
                    strip_cyrillic_asides(t["english"], segments=False),
                    fixes,
                    "english_asides",
                )
    elif exercise_type == "translations":
        if uk and item.get("target"):
            _set(item, "target", fix_homoglyphs(item["target"]), fixes, "homoglyphs")
        if item.get("english"):
            _set(
                item,
                "english",
                strip_cyrillic_asides(item["english"], segments=False),
                fixes,
                "english_asides",
            )
    elif exercise_type == "fill_in_blank":
        if uk:
            for key in ("full_sentence", "answer", "distractor_1", "distractor_2"):
                if item.get(key):
                    _set(item, key, fix_homoglyphs(item[key]), fixes, "homoglyphs")
        sentence, answer = (
            item.get("full_sentence") or "",
            (item.get("answer") or "").strip(),
        )
        blanks = re.findall(r"_+", sentence)
        # The model returned the blanked sentence: put the answer back in.
        if (
            len(blanks) == 1
            and answer
            and "_" not in answer
            and not _occurrences(sentence, answer)
        ):
            _set(
                item,
                "full_sentence",
                re.sub(r"_+", lambda m: answer, sentence, count=1),
                fixes,
                "blank_filled",
            )
        if item.get("translation"):
            _set(
                item,
                "translation",
                strip_cyrillic_asides(item["translation"], segments=False),
                fixes,
                "english_asides",
            )
    return fixes


def normalize_item(exercise_type: str, item: Dict, language: str) -> List[str]:
    if exercise_type == "vocabulary":
        return normalize_vocab(item, language)
    return normalize_exercise(exercise_type, item, language)


# --------------------------------------------------------------------------
# Ukrainian transliteration (official national system, KMU resolution 55/2010)
# --------------------------------------------------------------------------
_UK_TRANSLIT = {
    "а": "a",
    "б": "b",
    "в": "v",
    "г": "h",
    "ґ": "g",
    "д": "d",
    "е": "e",
    "є": ("ye", "ie"),
    "ж": "zh",
    "з": "z",
    "и": "y",
    "і": "i",
    "ї": ("yi", "i"),
    "й": ("y", "i"),
    "к": "k",
    "л": "l",
    "м": "m",
    "н": "n",
    "о": "o",
    "п": "p",
    "р": "r",
    "с": "s",
    "т": "t",
    "у": "u",
    "ф": "f",
    "х": "kh",
    "ц": "ts",
    "ч": "ch",
    "ш": "sh",
    "щ": "shch",
    "ь": "",
    "ю": ("yu", "iu"),
    "я": ("ya", "ia"),
    "'": "",
    "’": "",
    "ʼ": "",
}


def transliterate_ukrainian(text: str) -> str:
    """Deterministic Latin transliteration (KMU 2010): 'Щастя' -> 'Shchastia'.

    Word-initial є/ї/й/ю/я use the y- forms; 'зг' -> 'zgh'. Stress marks are dropped.
    """
    text = strip_stress(text or "")
    out = []
    prev_letter = False
    for i, ch in enumerate(text):
        low = ch.lower()
        if low not in _UK_TRANSLIT:
            out.append(ch)
            prev_letter = ch.isalpha()
            continue
        val = _UK_TRANSLIT[low]
        if isinstance(val, tuple):
            val = val[1] if prev_letter else val[0]
        if low == "г" and i > 0 and text[i - 1].lower() == "з":
            val = "gh"
        if ch.isupper() and val:
            nxt = text[i + 1] if i + 1 < len(text) else ""
            val = val.upper() if (nxt.isupper() and len(val) > 1) else val.capitalize()
        out.append(val)
        prev_letter = low not in ("'", "’", "ʼ") or prev_letter
    return "".join(out)


def normalize_ukrainian_vocab(item: Dict) -> Dict:
    """Free auto-fixes before checking: move stray stress marks out of the plain fields."""
    if item.get("stressed"):
        # 'ім'я ́' -> 'ім'я́' (a space slipped in before the combining mark)
        item["stressed"] = re.sub(r"\s+" + STRESS, STRESS, item["stressed"]).strip()
    display = item.get("display_form") or ""
    if STRESS in display and not (item.get("stressed") or "").strip():
        item["stressed"] = display
    for key in ("display_form", "lemma", "example_sentence", "plural"):
        if item.get(key):
            item[key] = strip_stress(item[key])
    return item
