# -*- coding: utf-8 -*-
"""Dictionary index build + lookup + enrichment (offline, tiny kaikki-shaped fixture)."""

import sqlite3

import pytest

from generation.utils.dictionary import (
    Dictionary,
    gloss_matches,
    index_path,
    single_stress_variants,
)
from kaikki_fixture import A, build


@pytest.fixture
def idx(tmp_path):
    return build(tmp_path)


@pytest.fixture
def uk(idx):
    return Dictionary(str(index_path(str(idx), "uk")), "uk")


@pytest.fixture
def fr(idx):
    return Dictionary(str(index_path(str(idx), "fr")), "fr")


def uk_item(
    display, english, stressed="", pos="noun", gender="masculine", plural="", note=""
):
    return {
        "lemma": display,
        "display_form": display,
        "english": english,
        "part_of_speech": pos,
        "gender": gender,
        "plural": plural,
        "stressed": stressed,
        "case_government": note,
    }


def test_build_skips_form_of_and_garbage(idx):
    con = sqlite3.connect(index_path(str(idx), "uk"))
    words = [r[0] for r in con.execute("SELECT word FROM entries")]
    assert "напою" not in words and words.count("замок") == 2
    assert (
        con.execute("SELECT value FROM meta WHERE key='license'")
        .fetchone()[0]
        .startswith("CC BY-SA")
    )


def test_wrong_stress_is_replaced_and_recorded(uk):
    it = uk_item(
        "напій", "drink", stressed=f"напо{A}й"
    )  # the real failure from the experiments
    res = uk.enrich(it)
    assert res.verified and it["stressed"] == f"напі{A}й"
    assert it["_dict_verified"] == 1 and it["_dict_source"].startswith("en.wiktionary:")
    assert "stressed" in it["_dict_fields"] and it["_ipa"] == "/напій/"


def test_homograph_chosen_by_gloss(uk):
    lock = uk_item("замок", "lock (on a door)", stressed=f"за{A}мок")
    uk.enrich(lock)
    assert lock["stressed"] == f"замо{A}к"
    castle = uk_item("замок", "castle", stressed=f"за{A}мок")
    r = uk.enrich(castle)
    assert castle["stressed"] == f"за{A}мок" and "stressed" not in r.changes


def test_gloss_mismatch_applies_nothing_ambiguous(uk):
    it = uk_item("замок", "bridge", stressed=f"за{A}мок")
    r = uk.enrich(it)
    assert r.found and not r.verified and it["_dict_verified"] == 0
    assert (
        it["stressed"] == f"за{A}мок"
    )  # two different stresses in the dictionary: left alone
    assert not it.get("_dict_fields")


def test_not_found_leaves_item_alone(uk):
    it = uk_item("кавуник", "coffee maker", stressed=f"каву{A}ник")
    r = uk.enrich(it)
    assert (
        not r.found and it["stressed"] == f"каву{A}ник" and it["_dict_verified"] is None
    )


def test_gender_plural_only_and_usually_plural_sense(uk):
    money = uk_item("гроші", "money", stressed=f"гроші{A}", plural="none")
    uk.enrich(money)
    assert money["gender"] == "plural_only" and money["stressed"] == f"гро{A}ші"
    assert money["plural"] == ""  # placeholder cleared
    weight = uk_item(
        "вага", "weight", stressed=f"вага{A}", gender="feminine", plural="ваги"
    )
    r = uk.enrich(weight)
    assert (
        weight["gender"] == "feminine" and "gender" not in r.changes
    )  # 'plural-only, usually' sense ignored


def test_genitive_note_corrected_but_prose_untouched(uk):
    it = uk_item("напій", "drink", stressed=f"напі{A}й", note="gen. sg. напоя")
    uk.enrich(it)
    assert (
        it["case_government"] == "gen. sg. напою"
        and "case_government" in it["_dict_fields"]
    )
    it2 = uk_item(
        "напій",
        "drink",
        stressed=f"напі{A}й",
        note="masculine noun; gen. sg. after 'до'",
    )
    uk.enrich(it2)
    assert it2["case_government"] == "masculine noun; gen. sg. after 'до'"


def test_phrase_stress_composed_from_forms(uk):
    it = uk_item("смачна кава", "tasty coffee", stressed="смачна кава́")
    r = uk.enrich(it)
    assert r.verified and it["stressed"] == f"смачна{A} ка{A}ва"


def test_capitalisation_only_difference_is_agreement(uk):
    it = uk_item("Кава", "coffee", stressed=f"ка{A}ва", gender="feminine")
    r = uk.enrich(it)
    assert "stressed" not in r.changes and it["stressed"] == f"Ка{A}ва"


def fr_item(display, english, gender, plural="", lemma=None, pos="noun"):
    return {
        "lemma": lemma or display.split()[-1],
        "display_form": display,
        "english": english,
        "part_of_speech": pos,
        "gender": gender,
        "plural": plural,
    }


def test_french_gender_and_article_fixed(fr):
    it = fr_item("le pomme", "apple", "masculine", plural="les pommes")
    r = fr.enrich(it)
    assert it["gender"] == "feminine" and it["display_form"] == "la pomme"
    assert r.changes["display_form"] == ("le pomme", "la pomme")
    metro = fr_item("le métro", "the metro, the underground", "feminine")
    fr.enrich(metro)
    assert metro["gender"] == "masculine" and metro["display_form"] == "le métro"


def test_french_plural_alternatives_placeholders_and_mass_nouns(fr):
    s = fr_item("le sandwich", "the sandwich", "masculine", plural="les sandwiches")
    r = fr.enrich(s)
    assert "plural" not in r.changes and s["plural"] == "les sandwiches"
    wrong = fr_item("la pomme", "apple", "feminine", plural="la pomme")
    fr.enrich(wrong)
    assert wrong["plural"] == "les pommes"
    money = fr_item("l'argent", "the money", "masculine", plural="—")
    fr.enrich(money)
    assert money["plural"] == ""  # not 'les argents'
    empty = fr_item("l'argent", "money", "masculine", plural="")
    fr.enrich(empty)
    assert empty["plural"] == ""


def test_french_head_noun_of_unlisted_phrase(fr):
    it = fr_item(
        "le station de métro",
        "the metro station",
        "masculine",
        lemma="station de métro",
    )
    r = fr.enrich(it)
    assert (
        r.verified
        and it["display_form"] == "la station de métro"
        and it["gender"] == "feminine"
    )
    assert it["_dict_source"].endswith("head=station")


def test_function_words_and_spelling_variants_match():
    assert gloss_matches("with", ["with"])
    assert gloss_matches("to apologise", ["to apologize"])
    assert gloss_matches("favourite", ["favorite"])
    assert not gloss_matches("intersection, crossroads", ["European spruce"])


def test_variant_stress_expansion():
    assert single_stress_variants(f"по{A}ми{A}лка") == [f"по{A}милка", f"поми{A}лка"]
