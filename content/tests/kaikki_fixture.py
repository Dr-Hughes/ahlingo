# -*- coding: utf-8 -*-
"""A tiny kaikki.org-shaped extract (same JSON layout as the real dumps) for offline tests."""

import gzip
import json
from pathlib import Path

A = "́"


def _noun(
    word,
    canonical,
    g,
    plural,
    glosses,
    genitive=None,
    lang="Ukrainian",
    code="uk",
    sense_tags=None,
):
    forms = [{"form": canonical, "tags": ["canonical", g] if g else ["canonical"]}]
    if plural:
        for p in plural if isinstance(plural, list) else [plural]:
            forms.append(
                {
                    "form": p,
                    "tags": ["nominative", "plural"] if code == "uk" else ["plural"],
                }
            )
    if genitive:
        forms.append({"form": genitive, "tags": ["genitive", "singular"]})
    letter = {"masculine": "m", "feminine": "f", "neuter": "n"}.get(g, "")
    return {
        "word": word,
        "lang": lang,
        "lang_code": code,
        "pos": "noun",
        "head_templates": [{"name": "noun", "expansion": f"{canonical} {letter}"}],
        "forms": forms,
        "senses": [{"glosses": [gl], "tags": list(sense_tags or [])} for gl in glosses],
        "sounds": [{"ipa": f"/{word}/"}],
    }


UK = [
    _noun(
        "напій",
        f"напі{A}й",
        "masculine",
        f"напо{A}ї",
        ["beverage; drink"],
        genitive=f"напо{A}ю",
    ),
    _noun("замок", f"за{A}мок", "masculine", f"за{A}мки", ["castle"]),
    _noun("замок", f"замо{A}к", "masculine", f"замки{A}", ["lock"]),
    _noun("кава", f"ка{A}ва", "feminine", None, ["coffee"]),
    {
        "word": "гроші",
        "lang": "Ukrainian",
        "lang_code": "uk",
        "pos": "noun",
        "head_templates": [{"name": "uk-noun", "expansion": "гро́ші • (hróši) pl"}],
        "forms": [{"form": f"гро{A}ші", "tags": ["canonical", "plural"]}],
        "senses": [{"glosses": ["money"], "tags": ["plural", "plural-only"]}],
    },
    {
        "word": "вага",
        "lang": "Ukrainian",
        "lang_code": "uk",
        "pos": "noun",
        "head_templates": [
            {"name": "uk-noun", "expansion": "вага́ • (vahá) f inan (genitive ваги́)"}
        ],
        "forms": [
            {"form": f"вага{A}", "tags": ["canonical", "feminine", "inanimate"]},
            {"form": f"ва{A}ги", "tags": ["nominative", "plural"]},
        ],
        "senses": [
            {"glosses": ["weight"]},
            {"glosses": ["scales"], "tags": ["plural", "plural-only", "usually"]},
        ],
    },
    {
        "word": "смачний",
        "lang": "Ukrainian",
        "lang_code": "uk",
        "pos": "adj",
        "forms": [
            {"form": f"смачни{A}й", "tags": ["canonical"]},
            {"form": f"смачна{A}", "tags": ["feminine", "nominative", "singular"]},
        ],
        "senses": [{"glosses": ["tasty, delicious"]}],
    },
    # pure form-of entry: skipped
    {
        "word": "напою",
        "lang": "Ukrainian",
        "lang_code": "uk",
        "pos": "noun",
        "senses": [
            {
                "glosses": ["genitive singular of напій"],
                "tags": ["form-of"],
                "form_of": [{"word": "напій"}],
            }
        ],
    },
]

FR = [
    _noun(
        "pomme",
        "pomme",
        "feminine",
        "pommes",
        ["apple (fruit)"],
        lang="French",
        code="fr",
    ),
    _noun(
        "métro",
        "métro",
        "masculine",
        "métros",
        ["subway, underground"],
        lang="French",
        code="fr",
    ),
    _noun(
        "sandwich",
        "sandwich",
        "masculine",
        ["sandwichs", "sandwiches"],
        ["sandwich (food)"],
        lang="French",
        code="fr",
    ),
    _noun(
        "argent",
        "argent",
        "masculine",
        "argents",
        ["silver", "money"],
        lang="French",
        code="fr",
    ),
    _noun(
        "station",
        "station",
        "feminine",
        "stations",
        ["station (stop for public transport)"],
        lang="French",
        code="fr",
    ),
    {
        "word": "avec",
        "lang": "French",
        "lang_code": "fr",
        "pos": "prep",
        "senses": [{"glosses": ["with"]}],
    },
]


def write_extract(path: Path, entries) -> Path:
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        for e in entries:
            fh.write(json.dumps(e, ensure_ascii=False) + "\n")
        fh.write("not json\n")  # robustness: garbage lines are skipped
    return path


def build(tmp_path: Path):
    """Build uk + fr indexes under tmp_path/index; returns the index dir."""
    from generation.utils.dictionary import build_index, index_path

    idx = tmp_path / "index"
    build_index(
        str(write_extract(tmp_path / "uk.jsonl.gz", UK)),
        str(index_path(str(idx), "uk")),
        "uk",
    )
    build_index(
        str(write_extract(tmp_path / "fr.jsonl.gz", FR)),
        str(index_path(str(idx), "fr")),
        "fr",
    )
    return idx
