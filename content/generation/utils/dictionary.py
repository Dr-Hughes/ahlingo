# -*- coding: utf-8 -*-
"""
Dictionary grounding for generated vocabulary (English Wiktionary via kaikki.org).

The LLM still chooses the lesson words and writes the examples; for every
vocabulary item we look the word up in a compact local index built from the
kaikki.org machine-readable extract of English Wiktionary and, when the entry
is found and its English gloss plausibly matches, take the stressed form,
gender and plural from the dictionary instead of trusting the model.

Data flow::

    kaikki.org JSONL (.jsonl or .jsonl.gz, untrusted, cached outside the repo)
        --build-->  <index_dir>/<code>.sqlite   (entries + stressed word forms)
        --lookup--> Dictionary.enrich(vocab_item)

Nothing here is language-specific except the small ``LANGUAGE_PROFILES``
table (articles to strip, article -> gender, reflexive prefixes); a language
without a profile still works (exact headword lookup).

Licence: Wiktionary content is CC BY-SA 4.0 (and GFDL). Anything derived from
the index that ships in the app must credit Wiktionary (see
CONTENT_GENERATION.md, "Dictionary grounding").

Build the index (once per language; the download is a separate, untrusted file)::

    uv run python -I content/generation/utils/dictionary.py build \
        --lang uk --input ~/.cache/ahlingo/kaikki/raw/kaikki.org-dictionary-Ukrainian.jsonl.gz
    uv run python -I content/generation/utils/dictionary.py lookup --lang uk напій
"""

import argparse
import gzip
import json
import logging
import os
import re
import sqlite3
import sys
import threading
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

log = logging.getLogger(__name__)

STRESS = "́"
DEFAULT_INDEX_DIR = os.path.join("~", ".cache", "ahlingo", "dictionaries")
SOURCE_NAME = "en.wiktionary"

# kaikki POS -> our PartOfSpeech
POS_MAP = {
    "noun": "noun",
    "verb": "verb",
    "adj": "adjective",
    "adv": "adverb",
    "pron": "pronoun",
    "prep": "preposition",
    "postp": "preposition",
    "conj": "conjunction",
    "num": "numeral",
    "phrase": "phrase",
    "prep_phrase": "phrase",
    "intj": "phrase",
    "proverb": "phrase",
    "particle": "other",
    "det": "other",
    "article": "other",
    "name": "other",
}
GENDER_TAGS = {"masculine": "masculine", "feminine": "feminine", "neuter": "neuter"}

# Per-language lookup rules, keyed by languages.code. Data, not code paths:
# adding a language means adding (optionally) one entry here.
LANGUAGE_PROFILES: Dict[str, Dict] = {
    "fr": {
        "articles": {
            "le ": "masculine",
            "la ": "feminine",
            "l'": None,
            "les ": None,
            "un ": "masculine",
            "une ": "feminine",
            "des ": None,
            "du ": "masculine",
            "de la ": "feminine",
            "de l'": None,
        },
        "article_for_gender": {
            ("le ", "masculine"): "la ",
            ("la ", "feminine"): "le ",
            ("un ", "masculine"): "une ",
            ("une ", "feminine"): "un ",
        },
        "reflexive": ["se ", "s'"],
        "plural_article": "les ",
        "plural_articles": ["les ", "des "],
    },
    "es": {
        "articles": {
            "el ": "masculine",
            "la ": "feminine",
            "los ": "masculine",
            "las ": "feminine",
            "un ": "masculine",
            "una ": "feminine",
        },
        "reflexive": [],
        "plural_article": {"masculine": "los ", "feminine": "las "},
    },
    "it": {
        "articles": {
            "il ": "masculine",
            "lo ": "masculine",
            "la ": "feminine",
            "l'": None,
            "i ": "masculine",
            "gli ": "masculine",
            "le ": "feminine",
            "un ": "masculine",
            "uno ": "masculine",
            "una ": "feminine",
            "un'": "feminine",
        },
        "reflexive": [],
    },
    "de": {
        "articles": {
            "der ": "masculine",
            "die ": None,
            "das ": "neuter",
            "ein ": None,
            "eine ": "feminine",
        },
        "reflexive": ["sich "],
        "plural_article": "die ",
        "plural_articles": ["die "],
    },
    "pt": {
        "articles": {
            "o ": "masculine",
            "a ": "feminine",
            "os ": "masculine",
            "as ": "feminine",
            "um ": "masculine",
            "uma ": "feminine",
        },
        "reflexive": [],
    },
    "uk": {"articles": {}, "reflexive": []},
}

_STOP = {
    "a",
    "an",
    "the",
    "to",
    "of",
    "be",
    "or",
    "and",
    "in",
    "on",
    "at",
    "for",
    "with",
    "by",
    "from",
    "as",
    "someone",
    "something",
    "oneself",
    "sb",
    "sth",
    "etc",
    "is",
    "it",
    "its",
    "into",
    "up",
    "out",
    "some",
    "any",
    "very",
    "not",
    "kind",
    "type",
    "used",
    "especially",
    "usually",
}
_EN_WORD = re.compile(r"[a-z]+")


# --------------------------------------------------------------------------
# Normalisation
# --------------------------------------------------------------------------
def strip_stress(text: str) -> str:
    return unicodedata.normalize(
        "NFC", unicodedata.normalize("NFC", text or "").replace(STRESS, "")
    )


def key_of(text: str) -> str:
    """Lookup key: NFC, no stress marks, lower case, typographic apostrophes unified."""
    t = strip_stress(text).lower().strip()
    t = t.replace("’", "'").replace("ʼ", "'")
    return re.sub(r"\s+", " ", t)


def _stem(w: str) -> str:
    for suf in ("ies", "es", "s", "ing", "ed"):
        if len(w) > len(suf) + 2 and w.endswith(suf):
            return w[: -len(suf)]
    return w


# British -> American spellings and a few near-synonyms that glosses use interchangeably.
_EN_SYNONYMS = {
    "cheque": "check",
    "grey": "gray",
    "dinner": "supper",
    "bill": "check",
    "receipt": "check",
    "underground": "subway",
    "metro": "subway",
    "lorry": "truck",
    "flat": "apartment",
    "shop": "store",
    "chemist": "pharmacy",
    "petrol": "gasoline",
    "queue": "line",
    "autumn": "fall",
    "ticket": "ticket",
    "cafe": "café",
}


def _en_norm(w: str) -> str:
    w = _EN_SYNONYMS.get(w, w)
    w = re.sub(r"is(e|ed|es|ing|ation)$", r"iz\1", w)
    w = re.sub(r"ys(e|ed|es|ing)$", r"yz\1", w)
    w = re.sub(r"our(s|ite|ites)?$", r"or\1", w)
    w = re.sub(r"tre(s)?$", r"ter\1", w)
    return _stem(w)


def _en_words(text: str) -> Set[str]:
    return {
        _en_norm(w)
        for w in _EN_WORD.findall((text or "").lower())
        if w not in _STOP and len(w) > 1
    }


def gloss_words(text: str) -> Set[str]:
    """Content words of an English gloss (lower-cased, normalised spelling, crude stem)."""
    return _en_words(re.sub(r"\([^)]*\)", " ", (text or "").lower())) or _en_words(text)


def gloss_matches(english: str, glosses: Sequence[str]) -> bool:
    """True if the LLM's English gloss shares a content word with any dictionary gloss.

    Deliberately lenient: it only has to catch a *different word* (homograph,
    wrong lemma), not judge translation quality.
    """
    mine = gloss_words(english)
    if not mine:  # function words: 'with', 'and', 'very'
        mine = {_en_norm(w) for w in _EN_WORD.findall((english or "").lower())}
        theirs = {_en_norm(w) for g in glosses for w in _EN_WORD.findall(g.lower())}
        return bool(mine & theirs)
    # parenthesised qualifiers in the dictionary gloss count too ("(fruit)")
    theirs: Set[str] = set()
    for g in glosses:
        theirs |= _en_words(g)
    return bool(mine & theirs)


def single_stress_variants(stressed: str) -> List[str]:
    """Wiktionary marks free/variant stress with several acutes in one word
    (e.g. 'по́ми́лка'). Return the single-mark variants of the whole phrase."""
    words_ = stressed.split(" ")
    options: List[List[str]] = []
    for w in words_:
        n = w.count(STRESS)
        if n <= 1:
            options.append([w])
            continue
        idx = [i for i, ch in enumerate(w) if ch == STRESS]
        opts = []
        for keep in idx:
            opts.append(
                "".join(ch for i, ch in enumerate(w) if ch != STRESS or i == keep)
            )
        options.append(opts)
    out = [""]
    for opts in options:
        out = [(o + " " + x).strip() for o in out for x in opts]
    return out[:16]


# --------------------------------------------------------------------------
# Building the index (parses untrusted JSON only; never executes anything)
# --------------------------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL,          -- key_of(word)
    word TEXT NOT NULL,         -- headword as in Wiktionary (no stress)
    pos TEXT,                   -- our PartOfSpeech
    raw_pos TEXT,
    canonical TEXT,             -- canonical (stressed, if the language marks stress) form
    gender TEXT,                -- 'masculine' | 'feminine' | 'neuter' | 'masculine,feminine' | 'plural_only' | NULL
    plural TEXT,                -- nominative plural (stressed if available)
    genitive TEXT,              -- genitive singular (stressed if available), where the source has it
    ipa TEXT,
    glosses TEXT NOT NULL       -- JSON list of short English glosses
);
CREATE INDEX IF NOT EXISTS idx_entries_key ON entries (key);
CREATE TABLE IF NOT EXISTS forms (
    key TEXT NOT NULL,          -- key_of(form)
    stressed TEXT NOT NULL,     -- the form with stress marks
    entry_id INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_forms_key ON forms (key);
"""

_SKIP_FORM_TAGS = {
    "romanization",
    "table-tags",
    "inflection-template",
    "class",
    "transliteration",
}


def _is_form_of(sense: Dict) -> bool:
    tags = set(sense.get("tags") or [])
    return bool(sense.get("form_of")) or "form-of" in tags


def _gender(entry: Dict) -> Optional[str]:
    """Gender from the headword (canonical form tags / head line), falling back to
    sense tags. A sense tagged 'plural-only, usually' does not make the noun plural-only.
    """
    head: Set[str] = set()
    for f in entry.get("forms") or []:
        if "canonical" in (f.get("tags") or []):
            head |= set(f.get("tags") or [])
    for h in entry.get("head_templates") or []:
        exp = h.get("expansion") or ""
        # "pomme f (plural pommes)", "напі́й • (napíj) m inan (...)", "gens m pl"
        text = exp.split(")", 1)[-1] if "•" in exp else exp
        toks = set(text.split("(")[0].replace(",", " ").split())
        for tok, g in (("m", "masculine"), ("f", "feminine"), ("n", "neuter")):
            if tok in toks:
                head.add(g)
        if {"pl", "p"} & toks:
            head.add("plural-only")
    senses = entry.get("senses") or []
    sense_tags = [set(s.get("tags") or []) for s in senses]
    if "plural-only" in head or (
        sense_tags and all("plural-only" in t for t in sense_tags)
    ):
        return "plural_only"
    genders = sorted({GENDER_TAGS[t] for t in head if t in GENDER_TAGS})
    if not genders:
        genders = sorted(
            {GENDER_TAGS[t] for ts in sense_tags for t in ts if t in GENDER_TAGS}
        )
    return ",".join(genders) or None


def _all_forms(
    forms: List[Dict], want: Set[str], avoid: Set[str] = frozenset()
) -> List[str]:
    out: List[str] = []
    for f in forms:
        tags = set(f.get("tags") or [])
        if want <= tags and not (tags & avoid) and not (tags & _SKIP_FORM_TAGS):
            form = (f.get("form") or "").strip()
            if form and form != "-" and not form.startswith("no-") and form not in out:
                out.append(form)
    return out


def _pick_form(
    forms: List[Dict], want: Set[str], avoid: Set[str] = frozenset()
) -> Optional[str]:
    for f in forms:
        tags = set(f.get("tags") or [])
        if want <= tags and not (tags & avoid) and not (tags & _SKIP_FORM_TAGS):
            form = (f.get("form") or "").strip()
            if form and form != "-" and not form.startswith("no-"):
                return form
    return None


def parse_entry(entry: Dict) -> Optional[Dict]:
    """Reduce one kaikki entry to the compact record we store (None = skip)."""
    word = (entry.get("word") or "").strip()
    raw_pos = entry.get("pos") or ""
    if not word or raw_pos in (
        "character",
        "symbol",
        "letter",
        "suffix",
        "prefix",
        "infix",
        "affix",
        "root",
    ):
        return None
    senses = [s for s in entry.get("senses") or [] if not _is_form_of(s)]
    glosses: List[str] = []
    for s in senses:
        for g in s.get("glosses") or []:
            g = g.strip()
            if g and g not in glosses:
                glosses.append(g[:160])
    if not glosses:
        return None  # pure inflected-form / alternative-form entry
    forms = entry.get("forms") or []
    canonical = _pick_form(forms, {"canonical"}) or word
    pos = POS_MAP.get(raw_pos, "other")
    plural = genitive = None
    if pos == "noun":
        plurals = _all_forms(forms, {"nominative", "plural"}) or _all_forms(
            forms,
            {"plural"},
            avoid={
                "genitive",
                "dative",
                "accusative",
                "instrumental",
                "locative",
                "vocative",
                "diminutive",
                "augmentative",
                "feminine",
                "masculine",
            },
        )
        plural = "|".join(plurals[:4]) or None  # alternatives separated by '|'
        genitive = _pick_form(forms, {"genitive", "singular"}) or _pick_form(
            forms, {"genitive"}, avoid={"plural"}
        )
    ipa = next((s["ipa"] for s in entry.get("sounds") or [] if s.get("ipa")), None)
    stressed_forms = set()
    for f in forms:
        form = (f.get("form") or "").strip()
        if (
            STRESS in unicodedata.normalize("NFC", form)
            and not set(f.get("tags") or []) & _SKIP_FORM_TAGS
        ):
            stressed_forms.add(unicodedata.normalize("NFC", form))
    if STRESS in canonical:
        stressed_forms.add(unicodedata.normalize("NFC", canonical))
    return {
        "key": key_of(word),
        "word": strip_stress(word),
        "pos": pos,
        "raw_pos": raw_pos,
        "canonical": unicodedata.normalize("NFC", canonical),
        "gender": _gender(entry) if pos == "noun" else None,
        "plural": plural,
        "genitive": genitive,
        "ipa": ipa,
        "glosses": glosses[:8],
        "stressed_forms": stressed_forms,
    }


def _open_text(path: str):
    if path.endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8")
    return open(path, "r", encoding="utf-8")


def build_index(
    input_path: str, out_path: str, lang_code: str, source_url: str = ""
) -> Dict[str, int]:
    """Build ``out_path`` (SQLite) from a kaikki per-language JSONL(.gz) extract."""
    out = Path(out_path).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".building")
    if tmp.exists():
        tmp.unlink()
    conn = sqlite3.connect(str(tmp))
    conn.executescript(SCHEMA)
    n_lines = n_entries = n_forms = 0
    with _open_text(os.path.expanduser(input_path)) as fh:
        for line in fh:
            n_lines += 1
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict):
                continue
            if lang_code and entry.get("lang_code") not in (None, lang_code):
                continue
            rec = parse_entry(entry)
            if rec is None:
                continue
            cur = conn.execute(
                "INSERT INTO entries (key, word, pos, raw_pos, canonical, gender, plural, genitive, ipa, glosses)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    rec["key"],
                    rec["word"],
                    rec["pos"],
                    rec["raw_pos"],
                    rec["canonical"],
                    rec["gender"],
                    rec["plural"],
                    rec["genitive"],
                    rec["ipa"],
                    json.dumps(rec["glosses"], ensure_ascii=False),
                ),
            )
            n_entries += 1
            for form in rec["stressed_forms"]:
                conn.execute(
                    "INSERT INTO forms (key, stressed, entry_id) VALUES (?,?,?)",
                    (key_of(form), form, cur.lastrowid),
                )
                n_forms += 1
    meta = {
        "source": SOURCE_NAME,
        "source_url": source_url,
        "input_file": os.path.basename(input_path),
        "lang_code": lang_code,
        "built_at": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "license": "CC BY-SA 4.0 (Wiktionary, via kaikki.org)",
        "entries": str(n_entries),
    }
    conn.executemany(
        "INSERT OR REPLACE INTO meta (key, value) VALUES (?,?)", meta.items()
    )
    conn.commit()
    conn.execute("VACUUM")
    conn.close()
    os.replace(tmp, out)
    return {"lines": n_lines, "entries": n_entries, "stressed_forms": n_forms}


# --------------------------------------------------------------------------
# Lookup + enrichment
# --------------------------------------------------------------------------
@dataclass
class Entry:
    word: str
    pos: str
    canonical: str
    gender: Optional[str]
    plural: Optional[str]
    genitive: Optional[str]
    ipa: Optional[str]
    glosses: List[str]


@dataclass
class EnrichResult:
    found: bool = False
    verified: bool = False  # entry found AND gloss matches -> fields applied
    headword: Optional[str] = None
    changes: Dict[str, Tuple] = field(default_factory=dict)  # field -> (old, new)
    disagreements: Dict[str, Tuple] = field(
        default_factory=dict
    )  # not applied (ambiguous)
    note: str = ""


class Dictionary:
    """Read-only lookups against one language's index (thread-safe)."""

    def __init__(self, path: str, lang_code: str):
        self.path = str(Path(path).expanduser())
        self.lang_code = lang_code
        self.profile = LANGUAGE_PROFILES.get(
            lang_code, {"articles": {}, "reflexive": []}
        )
        self._local = threading.local()
        meta = dict(self._conn().execute("SELECT key, value FROM meta").fetchall())
        self.version = meta.get("built_at", "")
        self.source = f"{SOURCE_NAME}:{meta.get('built_at', '')}"
        self.marks_stress = bool(
            self._conn().execute("SELECT 1 FROM forms LIMIT 1").fetchone()
        )

    def _conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        if c is None:
            c = sqlite3.connect(
                f"file:{self.path}?mode=ro", uri=True, check_same_thread=False
            )
            self._local.conn = c
        return c

    # ------------------------------------------------------------ raw lookups
    def entries(self, text: str) -> List[Entry]:
        rows = (
            self._conn()
            .execute(
                "SELECT word, pos, canonical, gender, plural, genitive, ipa, glosses FROM entries WHERE key = ?",
                (key_of(text),),
            )
            .fetchall()
        )
        return [
            Entry(r[0], r[1], r[2], r[3], r[4], r[5], r[6], json.loads(r[7]))
            for r in rows
        ]

    def stressed_forms(self, word: str) -> Set[str]:
        rows = self._conn().execute(
            "SELECT DISTINCT stressed FROM forms WHERE key = ?", (key_of(word),)
        )
        return {r[0] for r in rows}

    # ------------------------------------------------------------ helpers
    def split_article(self, display: str) -> Tuple[str, str]:
        """('la ', 'pomme') for 'la pomme'; ('', word) if no article."""
        low = key_of(display)
        for art in sorted(self.profile.get("articles", {}), key=len, reverse=True):
            if low.startswith(art) and len(low) > len(art):
                return display[: len(art)], display[len(art) :].strip()
        return "", display.strip()

    def candidate_keys(self, item: Dict) -> List[str]:
        display = item.get("display_form") or ""
        lemma = item.get("lemma") or ""
        _, bare = self.split_article(display)
        # The display form is what the learner sees, so it wins; the model's
        # 'lemma' field is only a fallback (it is sometimes a different word).
        keys = [bare, display, lemma]
        for refl in self.profile.get("reflexive", []):
            for k in list(keys):
                if key_of(k).startswith(refl):
                    keys.append(k[len(refl) :].strip())
        out = []
        for k in keys:
            if k and key_of(k) not in [key_of(x) for x in out]:
                out.append(k)
        return out

    def find(self, item: Dict) -> Tuple[Optional[str], List[Entry]]:
        for k in self.candidate_keys(item):
            es = self.entries(k)
            if es:
                return k, es
        return None, []

    def compose_stress(self, phrase: str) -> Optional[str]:
        """Stress a multi-word phrase word by word from the forms table.

        Returns None unless every word of 2+ vowels has exactly one unambiguous
        stressed form (single-vowel words need no mark)."""
        out = []
        for w in phrase.split(" "):
            core = w.strip(",.!?;:")
            if not core:
                out.append(w)
                continue
            forms = {f for f in self.stressed_forms(core) if f.count(STRESS) == 1}
            # forms table keys are lower-case; keep the original capitalisation
            if len(forms) == 1:
                f = forms.pop()
                if strip_stress(f).lower() == strip_stress(core).lower():
                    out.append(w.replace(core, _match_case(f, core)))
                    continue
                return None
            if not forms and sum(ch.lower() in _VOWELS for ch in core) <= 1:
                out.append(w)
                continue
            return None
        return " ".join(out)

    # ------------------------------------------------------------ enrichment
    def enrich(self, item: Dict, apply: bool = True) -> EnrichResult:
        """Look ``item`` (a vocabulary dict) up and, if verified, overwrite
        stressed / gender / plural with the dictionary's values.

        Sets ``item['_dict_source']``, ``item['_dict_verified']`` and ``item['_ipa']`` (1 = found and
        gloss matches -> dictionary values applied, 0 = found but the gloss did
        not match any sense -> nothing applied, None = not found) and
        ``item['_dict_fields']`` (the fields that now come from the dictionary).
        """
        res = EnrichResult()
        item.setdefault("_dict_source", None)
        item.setdefault("_dict_verified", None)
        matched_key, cands = self.find(item)
        pos = item.get("part_of_speech")
        english = item.get("english") or ""
        display = item.get("display_form") or ""
        if not cands:
            if (
                pos == "noun"
                and self.profile.get("articles")
                and " " in display.strip()
            ):
                self._head_noun(item, res, apply)
                return res
            # Multi-word Ukrainian-style phrases: stress can still be composed.
            if self.marks_stress and " " in display.strip():
                comp = self.compose_stress(display.strip())
                if comp:
                    res.found = True
                    res.note = "stress composed word by word"
                    self._apply_stress(item, [comp], res, apply)
                    if res.changes.get("stressed") or item.get("stressed") == comp:
                        item["_dict_source"] = self.source + ":composed"
                        item["_dict_verified"] = 1
                        res.verified = True
                    item.setdefault("_dict_fields", []).append("stressed")
            return res
        res.found = True
        same_pos = [e for e in cands if e.pos == pos] or (
            [e for e in cands if e.pos == "phrase"] if pos == "phrase" else []
        )
        pool = same_pos or cands
        matching = [e for e in pool if gloss_matches(english, e.glosses)]
        if not matching and same_pos:
            matching = [e for e in cands if gloss_matches(english, e.glosses)]
        res.headword = cands[0].word
        item["_dict_source"] = f"{self.source}:{strip_stress(matched_key or '')}"
        if not matching:
            # Found, but none of the senses matches the gloss: possibly a
            # different word. Only apply values all candidates agree on.
            item["_dict_verified"] = 0
            res.note = "gloss matches no sense"
            pool_vals = {e.canonical for e in pool}
            if (
                len(pool_vals) == 1
                and self.marks_stress
                and matched_key
                and key_of(matched_key) == key_of(display)
            ):
                self._apply_stress(item, list(pool_vals), res, apply)
            return res
        item["_dict_verified"] = 1
        res.verified = True
        fields: List[str] = []

        # ---- stress (languages whose dictionary marks stress)
        if self.marks_stress:
            canon = {e.canonical for e in matching if STRESS in e.canonical}
            if matched_key and key_of(matched_key) == key_of(display) and canon:
                if self._apply_stress(item, sorted(canon), res, apply):
                    fields.append("stressed")
            elif " " in display.strip():
                comp = self.compose_stress(display.strip())
                if comp and self._apply_stress(item, [comp], res, apply):
                    fields.append("stressed")

        # ---- gender / plural (nouns only)
        nouns = [e for e in matching if e.pos == "noun"]
        if pos == "noun" and nouns:
            genders = {e.gender for e in nouns if e.gender}
            if len(genders) == 1:
                g = genders.pop()
                llm_g = item.get("gender")
                allowed = g.split(",")
                if llm_g not in allowed:
                    new = allowed[0] if len(allowed) == 1 else None
                    if new:
                        res.changes["gender"] = (llm_g, new)
                        if apply:
                            item["gender"] = new
                        fields.append("gender")
                        self._fix_article(item, new, res, apply)
                    else:
                        res.disagreements["gender"] = (llm_g, g)
                else:
                    fields.append("gender")
                    if len(allowed) == 1:
                        self._fix_article(item, allowed[0], res, apply)
            plural_sets = {e.plural for e in nouns if e.plural}
            if len(plural_sets) == 1:
                if self._apply_plural(item, plural_sets.pop().split("|"), res, apply):
                    fields.append("plural")
            gens = {e.genitive for e in nouns if e.genitive}
            if len(gens) == 1:
                if self._check_genitive(item, gens.pop(), res, apply):
                    fields.append("case_government")
        ipa = next((e.ipa for e in matching if e.ipa), None)
        if (
            ipa
            and not item.get("_ipa")
            and matched_key
            and key_of(matched_key) == key_of(self.split_article(display)[1])
        ):
            item["_ipa"] = ipa
        item["_dict_fields"] = sorted(set(item.get("_dict_fields", []) + fields))
        return res

    def _head_noun(self, item: Dict, res: EnrichResult, apply: bool):
        """Noun phrases not in the dictionary ('la station de métro'): the
        article must agree with the head noun (first word after the article in
        article languages). Only gender/article are checked."""
        display = (item.get("display_form") or "").strip()
        art, bare = self.split_article(display)
        head = re.split(r"[\s-]", bare, maxsplit=1)[0]
        nouns = [e for e in self.entries(head) if e.pos == "noun"]
        genders = {e.gender for e in nouns if e.gender}
        if not nouns or len(genders) != 1:
            return
        res.found = True
        res.note = f"head noun '{head}'"
        item["_dict_source"] = f"{self.source}:head={head}"
        if not any(gloss_matches(item.get("english") or "", e.glosses) for e in nouns):
            item["_dict_verified"] = 0
            return
        item["_dict_verified"] = 1
        res.verified = True
        allowed = genders.pop().split(",")
        if item.get("gender") not in allowed and len(allowed) == 1:
            res.changes["gender"] = (item.get("gender"), allowed[0])
            if apply:
                item["gender"] = allowed[0]
        if len(allowed) == 1:
            self._fix_article(item, allowed[0], res, apply)
        item["_dict_fields"] = sorted(set(item.get("_dict_fields", []) + ["gender"]))

    def _apply_stress(
        self, item: Dict, options: List[str], res: EnrichResult, apply: bool
    ) -> bool:
        display = (item.get("display_form") or "").strip()
        old = item.get("stressed") or ""
        variants: List[str] = []
        for o in options:
            variants += single_stress_variants(o)
        variants = [
            _match_case(v, display) for v in variants if key_of(v) == key_of(display)
        ]
        if not variants:
            return False
        norm_old = unicodedata.normalize("NFC", old)
        lower = {v.lower(): v for v in variants}
        if norm_old.lower() in lower:
            if apply and norm_old not in variants:
                item["stressed"] = lower[norm_old.lower()]  # capitalisation only
            return True  # agrees (one of the accepted variants)
        new = variants[0]
        if len(variants) > 1 and old:
            # several accepted stresses and the model chose none of them
            res.disagreements["stressed"] = (old, " / ".join(variants))
        res.changes["stressed"] = (old or None, new)
        if apply:
            item["stressed"] = new
        return True

    def _apply_plural(
        self, item: Dict, dict_plurals: List[str], res: EnrichResult, apply: bool
    ) -> bool:
        """Replace a wrong plural with the dictionary's. Empty plurals are left
        empty (dictionaries list plurals for mass nouns: 'les argents');
        placeholders such as '—' or 'none' are cleared. True if the stored
        plural now agrees with the dictionary."""
        old = (item.get("plural") or "").strip()
        if key_of(old) in _PLACEHOLDERS:
            if old:
                res.changes["plural"] = (old, None)
                if apply:
                    item["plural"] = ""
            return False
        if not old:
            return False
        art, old_bare = self.split_article(old)
        plains = [strip_stress(p) if self.marks_stress else p for p in dict_plurals]
        if key_of(old_bare) in {key_of(p) for p in plains}:
            return True
        new = self._plural_article(item, art) + plains[0]
        res.changes["plural"] = (old, new)
        if apply:
            item["plural"] = new
        return True

    def _plural_article(self, item: Dict, old_article: str) -> str:
        pa = self.profile.get("plural_article")
        if not pa:
            return ""
        arts = self.profile.get("articles", {})
        ak = (
            key_of(old_article) + ("" if old_article.endswith("'") else " ")
            if old_article
            else ""
        )
        if isinstance(pa, dict):
            return pa.get(item.get("gender"), "")
        # keep an existing plural article ('des ' stays 'des '), otherwise the default
        if ak and ak in self.profile.get("plural_articles", []) and ak in arts:
            return old_article if old_article.endswith(" ") else old_article + " "
        return pa

    def _check_genitive(
        self, item: Dict, dict_gen: str, res: EnrichResult, apply: bool
    ) -> bool:
        """Ukrainian-style noun notes 'gen. sg. <form>': correct the form from the dictionary."""
        note = item.get("case_government") or ""
        m = _GEN_NOTE.search(note)
        plain = strip_stress(dict_gen)
        if not m or (m.group(1).isascii() and not plain.isascii()):
            return False  # no form given ("gen. sg. after 'до'")
        if key_of(m.group(1)) == key_of(plain):
            return True
        new = note[: m.start(1)] + plain + note[m.end(1) :]
        res.changes["case_government"] = (note, new)
        if apply:
            item["case_government"] = new
        return True

    def _fix_article(self, item: Dict, gender: str, res: EnrichResult, apply: bool):
        swaps = self.profile.get("article_for_gender") or {}
        display = item.get("display_form") or ""
        art, bare = self.split_article(display)
        art_key = key_of(art) + " " if art and not art.endswith("'") else key_of(art)
        art_gender = self.profile.get("articles", {}).get(art_key)
        if not art or art_gender in (None, gender):
            return
        new_art = swaps.get((art_key, art_gender))
        if not new_art:
            return
        if art[:1].isupper():
            new_art = new_art.capitalize()
        new = new_art + bare
        res.changes["display_form"] = (display, new)
        if apply:
            item["display_form"] = new


_PLACEHOLDERS = {
    "",
    "-",
    "—",
    "–",
    "none",
    "n/a",
    "na",
    "null",
    ",",
    "no plural",
    "/",
    "—.",
    "н/д",
    "немає",
    "нема",
    "-/-",
}
_GEN_NOTE = re.compile(r"gen\.?\s*sg\.?\s*:?\s*([^\s;,.()]+)", re.IGNORECASE)
_VOWELS = set("aeiouyаеєиіїоуюяàâéèêëîïôûùüÿœæ")


def _match_case(form: str, like: str) -> str:
    if like[:1].isupper() and form[:1].islower():
        return form[:1].upper() + form[1:]
    return form


# --------------------------------------------------------------------------
# Registry (one Dictionary per language code, loaded lazily)
# --------------------------------------------------------------------------
_REGISTRY: Dict[Tuple[str, str], Optional[Dictionary]] = {}
_REG_LOCK = threading.Lock()


def index_path(index_dir: str, lang_code: str) -> Path:
    return (
        Path(os.path.expanduser(index_dir or DEFAULT_INDEX_DIR)) / f"{lang_code}.sqlite"
    )


def get_dictionary(
    lang_code: Optional[str], index_dir: Optional[str] = None
) -> Optional[Dictionary]:
    """The language's Dictionary, or None (with one warning) if no index is built."""
    if not lang_code:
        return None
    key = (index_dir or DEFAULT_INDEX_DIR, lang_code)
    with _REG_LOCK:
        if key not in _REGISTRY:
            path = index_path(key[0], lang_code)
            if path.exists():
                try:
                    _REGISTRY[key] = Dictionary(str(path), lang_code)
                except sqlite3.Error as exc:
                    log.warning(
                        "dictionary index %s unusable (%s); continuing without it",
                        path,
                        exc,
                    )
                    _REGISTRY[key] = None
            else:
                log.warning(
                    "no dictionary index for '%s' at %s; vocabulary is not dictionary-checked "
                    "(build it with content/generation/utils/dictionary.py build)",
                    lang_code,
                    path,
                )
                _REGISTRY[key] = None
        return _REGISTRY[key]


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
KAIKKI_URL = (
    "https://kaikki.org/dictionary/{name}/kaikki.org-dictionary-{name}.jsonl.gz"
)


def main(argv=None):
    p = argparse.ArgumentParser(
        description="Build / query the Wiktionary (kaikki.org) dictionary index"
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser(
        "build", help="Build <index-dir>/<lang>.sqlite from a kaikki JSONL(.gz) file"
    )
    b.add_argument(
        "--lang", required=True, help="Language code as in languages.code, e.g. uk, fr"
    )
    b.add_argument(
        "--input",
        required=True,
        help="kaikki.org per-language extract (.jsonl or .jsonl.gz), downloaded separately, e.g. "
        + KAIKKI_URL.format(name="Ukrainian"),
    )
    b.add_argument("--index-dir", default=DEFAULT_INDEX_DIR)
    b.add_argument("--source-url", default="")
    q = sub.add_parser("lookup", help="Print the entries for a word")
    q.add_argument("--lang", required=True)
    q.add_argument("--index-dir", default=DEFAULT_INDEX_DIR)
    q.add_argument("words", nargs="+")
    args = p.parse_args(argv)
    if args.cmd == "build":
        out = index_path(args.index_dir, args.lang)
        stats = build_index(args.input, str(out), args.lang, args.source_url)
        print(f"built {out}: {stats}")
        return 0
    d = Dictionary(str(index_path(args.index_dir, args.lang)), args.lang)
    for w in args.words:
        for e in d.entries(w):
            print(json.dumps(e.__dict__, ensure_ascii=False))
        print(w, "forms:", sorted(d.stressed_forms(w)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
