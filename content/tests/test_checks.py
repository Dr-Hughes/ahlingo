# -*- coding: utf-8 -*-
"""Unit tests for the deterministic checks and similarity index (no server needed)."""

from generation.utils.checks import (
    SimilarityIndex,
    conversation_issues,
    fill_in_blank_issues,
    fold,
    make_blank,
    normalize_ukrainian_vocab,
    transliterate_ukrainian,
    pair_set_issues,
    script_issues,
    strip_stress,
    translation_issues,
    vocab_issues,
)

STRESS = "́"


def fib(**kw):
    base = {
        "lesson_number": 1,
        "full_sentence": "Je voudrais un café, s'il vous plaît.",
        "answer": "café",
        "distractor_1": "pain",
        "distractor_2": "fromage",
        "translation": "I would like a coffee, please.",
        "explanation": "café is a drink you order",
        "why_wrong_1": "pain is bread",
        "why_wrong_2": "fromage is cheese",
        "grammar_note": "un + masculine noun",
        "vocabulary_used": ["café"],
    }
    base.update(kw)
    return base


class TestFold:
    def test_latin_accents_and_case(self):
        assert fold("Évidemment  Café") == "evidemment cafe"

    def test_cyrillic_letters_preserved_stress_removed(self):
        assert fold("Ї" + STRESS + "жа") == "їжа"
        assert fold("йогурт") == "йогурт"  # й must not collapse to и
        assert fold("йогурт") != fold("иогурт")

    def test_strip_stress(self):
        assert strip_stress("я" + STRESS + "блуко") == "яблуко"


class TestMakeBlank:
    def test_blank_and_position_computed(self):
        sentence, pos, issues = make_blank(
            "Je voudrais un café, s'il vous plaît.", "café"
        )
        assert issues == []
        assert sentence == "Je voudrais un _, s'il vous plaît."
        assert sentence.split()[pos].startswith("_")
        assert pos == 3

    def test_multiword_answer(self):
        sentence, pos, issues = make_blank(
            "Я хочу замовити борщ сьогодні.", "замовити борщ"
        )
        assert issues == [] and sentence == "Я хочу _ сьогодні." and pos == 2

    def test_answer_missing(self):
        assert make_blank("Je bois du thé.", "café")[2]

    def test_answer_twice_rejected(self):
        _, _, issues = make_blank("Le café et le café.", "café")
        assert any("exactly once" in i for i in issues)

    def test_elided_form_rejected(self):
        _, _, issues = make_blank("Je bois de l'eau.", "eau")
        assert issues and "whole word" in issues[0]

    def test_partial_word_rejected(self):
        assert make_blank("Je mange une pomme.", "pom")[2]

    def test_existing_underscore_rejected(self):
        assert make_blank("Je mange _ pomme.", "pomme")[2]


class TestFillInBlankIssues:
    def test_valid_item_produces_db_row(self):
        issues, row = fill_in_blank_issues(fib(), "French")
        assert issues == []
        assert row["sentence"].count("_") == 1
        assert row["correct_answer"] == "café"
        assert row["blank_position"] == 3
        assert row["explanation"]

    def test_distractor_equal_to_answer_ignoring_accents(self):
        issues, row = fill_in_blank_issues(fib(distractor_1="Cafe"), "French")
        assert row is None and any("must all differ" in i for i in issues)

    def test_distractor_present_in_sentence(self):
        issues, _ = fill_in_blank_issues(fib(distractor_1="vous"), "French")
        assert any("already appears" in i for i in issues)

    def test_too_many_words(self):
        issues, _ = fill_in_blank_issues(
            fib(distractor_2="un très bon fromage"), "French"
        )
        assert any("at most 3 words" in i for i in issues)

    def test_translation_with_blank(self):
        issues, _ = fill_in_blank_issues(
            fib(translation="I would like a ___"), "French"
        )
        assert any("without blanks" in i for i in issues)

    def test_ukrainian_script(self):
        item = fib(
            full_sentence="Я хочу чай з лимоном.",
            answer="чай",
            distractor_1="кава",
            distractor_2="tea",
            translation="I want tea with lemon.",
        )
        issues, _ = fill_in_blank_issues(item, "Ukrainian")
        assert any("Latin" in i for i in issues)

    def test_empty_field(self):
        issues, row = fill_in_blank_issues(fib(explanation=""), "French")
        assert row is None and "explanation is empty" in issues


class TestScript:
    def test_russian_letters_flagged(self):
        issues = script_issues("Это вкусный борщ", "Ukrainian", "x")
        assert any("Russian-only" in i for i in issues)

    def test_russian_words_flagged(self):
        issues = script_issues("Де знаходиться отель?", "Ukrainian", "x")
        assert any("готель" in i for i in issues)
        assert script_issues("Де знаходиться готель?", "Ukrainian", "x") == []

    def test_clean_ukrainian(self):
        assert script_issues("Це смачний борщ, будь ласка!", "Ukrainian", "x") == []

    def test_cyrillic_in_french(self):
        assert script_issues("Bonjour друг", "French", "x")


class TestVocab:
    def fr(self, **kw):
        base = {
            "lemma": "pomme",
            "display_form": "la pomme",
            "english": "apple",
            "part_of_speech": "noun",
            "gender": "feminine",
            "plural": "les pommes",
            "example_sentence": "Je mange une pomme.",
            "example_translation": "I eat an apple.",
        }
        base.update(kw)
        return base

    def uk(self, **kw):
        base = {
            "lemma": "яблуко",
            "display_form": "яблуко",
            "english": "apple",
            "part_of_speech": "noun",
            "gender": "neuter",
            "plural": "яблука",
            "stressed": "я" + STRESS + "блуко",
            "transliteration": "yabluko",
            "case_government": "gen. sg. яблука",
            "example_sentence": "Я їм яблуко.",
            "example_translation": "I am eating an apple.",
        }
        base.update(kw)
        return base

    def test_french_noun_needs_article(self):
        assert vocab_issues(self.fr(), "French") == []
        assert any(
            "article" in i
            for i in vocab_issues(self.fr(display_form="pomme"), "French")
        )
        assert vocab_issues(self.fr(display_form="l'eau", lemma="eau"), "French") == []

    def test_runaway_example_rejected(self):
        issues = vocab_issues(
            self.fr(example_sentence="Je mange une pomme " * 20), "French"
        )
        assert any("too long" in i for i in issues)

    def test_ukrainian_valid(self):
        assert vocab_issues(self.uk(), "Ukrainian") == []

    def test_ukrainian_stress_must_match_plain(self):
        issues = vocab_issues(self.uk(stressed="я" + STRESS + "блоко"), "Ukrainian")
        assert any("must equal display_form" in i for i in issues)

    def test_ukrainian_missing_or_double_stress(self):
        assert any(
            "needs a stress mark" in i
            for i in vocab_issues(self.uk(stressed="яблуко"), "Ukrainian")
        )
        double = "я" + STRESS + "блу" + STRESS + "ко"
        assert any(
            "more than one" in i
            for i in vocab_issues(self.uk(stressed=double), "Ukrainian")
        )

    def test_ukrainian_stress_in_plain_field(self):
        issues = vocab_issues(self.uk(display_form="я" + STRESS + "блуко"), "Ukrainian")
        assert any("must not contain stress" in i for i in issues)

    def test_transliteration_is_deterministic(self):
        assert transliterate_ukrainian("Щастя") == "Shchastia"
        assert transliterate_ukrainian("Згорани") == "Zghorany"
        assert transliterate_ukrainian("яблуко") == "yabluko"
        assert transliterate_ukrainian("м'ясо") == "miaso"
        assert transliterate_ukrainian("Юрій") == "Yurii"
        assert transliterate_ukrainian("молоко" + STRESS) == "moloko"

    def test_normalize_moves_stress(self):
        item = normalize_ukrainian_vocab(
            self.uk(display_form="я" + STRESS + "блуко", stressed="")
        )
        assert (
            item["display_form"] == "яблуко"
            and item["stressed"] == "я" + STRESS + "блуко"
        )

    def test_pair_set(self):
        items = [{"english": f"w{i}", "display_form": f"x{i}"} for i in range(5)]
        assert pair_set_issues(items) == []
        assert pair_set_issues(items[:4])
        assert pair_set_issues(items + [{"english": "w0", "display_form": "y"}])


class TestConversationAndTranslation:
    def conv(self, speakers=("Marie", "Paul", "Marie", "Paul")):
        return {
            "summary": "Ordering coffee.",
            "grammar_note": "vouloir",
            "turns": [
                {
                    "speaker": s,
                    "message": f"Message numéro {i}",
                    "english": f"Message {i}",
                }
                for i, s in enumerate(speakers)
            ],
        }

    def test_valid_conversation(self):
        assert conversation_issues(self.conv(), "French") == []

    def test_non_alternating(self):
        assert any(
            "alternate" in i
            for i in conversation_issues(self.conv(("A", "A", "B", "A")), "French")
        )

    def test_placeholder_speaker_names(self):
        assert any(
            "first names" in i
            for i in conversation_issues(self.conv(("A", "B", "A", "B")), "French")
        )

    def test_too_short(self):
        assert conversation_issues(self.conv(("A", "B")), "French")

    def test_translation(self):
        ok = {
            "english": "I would like tea.",
            "target": "Je voudrais du thé.",
            "grammar_note": "x",
        }
        assert translation_issues(ok, "French") == []
        assert translation_issues(dict(ok, target=ok["english"]), "French")


class TestSimilarity:
    def test_exact_and_near_duplicates(self):
        idx = SimilarityIndex("translations", threshold=0.6)
        idx.add_text("Je voudrais un café, s'il vous plaît.")
        assert idx.check({"target": "je voudrais un cafe, s'il vous plait."})
        assert idx.check({"target": "Je voudrais un café s'il vous plaît maintenant."})
        assert idx.check({"target": "Où est la gare la plus proche ?"}) is None

    def test_vocabulary_exact_only(self):
        idx = SimilarityIndex("vocabulary")
        idx.add_text("la pomme")
        assert idx.check_text("La Pomme")
        assert idx.check_text("la poire") is None

    def test_conversation_key_uses_messages(self):
        idx = SimilarityIndex("conversations")
        conv = {
            "turns": [
                {"message": "Bonjour, je voudrais réserver une table pour deux."},
                {"message": "Bien sûr, pour quelle heure ?"},
            ]
        }
        idx.add(conv)
        assert idx.check(conv)


# --------------------------------------------------------------------------
# Deterministic auto-fixes (normalize_*): mechanical problems never reach a repair round
# --------------------------------------------------------------------------
from generation.utils.checks import (  # noqa: E402
    english_issues,
    fix_homoglyphs,
    normalize_exercise,
    normalize_vocab,
    strip_cyrillic_asides,
    trim_sentences,
    word_count,
)


def _vocab(**kw):
    base = {
        "lemma": "тут",
        "display_form": "тут",
        "english": "here",
        "part_of_speech": "adverb",
        "gender": "masculine",
        "plural": "",
        "stressed": "тут",
        "case_government": "",
        "example_sentence": "Я тут.",
        "example_translation": "I am here.",
    }
    base.update(kw)
    return base


def test_gender_and_plural_only_for_nouns():
    it = _vocab(gender="masculine", plural="тути")
    fixes = normalize_vocab(it, "Ukrainian")
    assert it["gender"] == "none" and it["plural"] == "" and "gender_non_noun" in fixes
    verb = {
        "lemma": "louer",
        "display_form": "louer",
        "english": "to rent",
        "part_of_speech": "verb",
        "gender": "plural_only",
        "plural": "louer",
        "example_sentence": "Je loue.",
        "example_translation": "I rent.",
    }
    normalize_vocab(verb, "French")
    assert verb["gender"] == "none" and verb["plural"] == ""
    adj = {
        "lemma": "grand",
        "display_form": "grand",
        "english": "big",
        "part_of_speech": "adjective",
        "gender": "masculine",
        "plural": "grands",
        "example_sentence": "Il est grand.",
        "example_translation": "He is tall.",
    }
    normalize_vocab(adj, "French")
    assert adj["gender"] == "none" and adj["plural"] == "grands"
    noun = {
        "lemma": "pomme",
        "display_form": "la pomme",
        "english": "apple",
        "part_of_speech": "noun",
        "gender": "none",
        "plural": "les pommes",
        "example_sentence": "Une pomme.",
        "example_translation": "An apple.",
    }
    normalize_vocab(noun, "French")
    assert noun["gender"] == "feminine" and noun["plural"] == "les pommes"
    assert vocab_issues(noun, "French") == []


def test_gloss_target_language_asides_removed():
    assert (
        strip_cyrillic_asides(
            "pleased, nice (used in 'дуже приємно' = very pleased to meet you)"
        )
        == "pleased, nice"
    )
    assert strip_cyrillic_asides("day; (у) день народження = birthday") == "day"
    assert (
        strip_cyrillic_asides(
            "to remain, to stay; 'залишитися на зв'язку' — to keep in touch"
        )
        == "to remain, to stay"
    )
    assert strip_cyrillic_asides("to have (3rd person: має)") == "to have"
    # nothing English would remain -> unchanged (the check then reports it)
    assert strip_cyrillic_asides("має") == "має"
    it = _vocab(
        display_form="добре",
        lemma="добре",
        english="well, fine (used in 'Добре, дякую' = Fine, thank you)",
    )
    normalize_vocab(it, "Ukrainian")
    assert (
        it["english"] == "well, fine" and english_issues(it["english"], "english") == []
    )


def test_example_translation_commentary_trimmed():
    long = (
        "There is a big bathroom in the room. — The plural has been corrected from 'les salles de bain' "
        "to 'les salles de bains', following the standard French rule that both elements of the compound "
        "noun take the plural marker. This is the form taught at beginner level."
    )
    it = {
        "lemma": "salle de bain",
        "display_form": "la salle de bain",
        "english": "bathroom",
        "part_of_speech": "noun",
        "gender": "feminine",
        "plural": "les salles de bains",
        "example_sentence": "Il y a une grande salle de bain.",
        "example_translation": long,
    }
    normalize_vocab(it, "French")
    assert it["example_translation"] == "There is a big bathroom in the room."
    assert vocab_issues(it, "French") == []
    assert (
        trim_sentences(
            "Do you know where it is? — NOTE: " + "word " * 40, 30, first_only=True
        )
        == "Do you know where it is?"
    )


def test_explanation_trimmed_at_sentence_boundary():
    expl = "First sentence explains the answer. " + " ".join(["More detail here."] * 30)
    item = {
        "explanation": expl,
        "full_sentence": "Je bois un café le matin.",
        "answer": "café",
    }
    normalize_exercise("fill_in_blank", item, "French")
    assert word_count(item["explanation"]) <= 80 and item["explanation"].startswith(
        "First sentence"
    )
    assert item["explanation"].endswith(".")


def test_homoglyphs_fixed_inside_cyrillic_words():
    assert fix_homoglyphs("зменшiть дозування") == "зменшіть дозування"
    assert fix_homoglyphs("пересеcти на") == "пересести на"
    assert (
        fix_homoglyphs("неsucha") == "неsucha"
    )  # real Latin letters: left for the check
    assert fix_homoglyphs("Wi-Fi тут") == "Wi-Fi тут"
    t = {
        "target": "Уважно перевiрте рецепт.",
        "english": "Check the prescription carefully.",
    }
    normalize_exercise("translations", t, "Ukrainian")
    assert script_issues(t["target"], "Ukrainian", "target") == []


def test_script_issues_name_the_tokens_and_allow_acronyms():
    issues = script_issues(
        "Чудова ідея! А що ти Radarish на десерт?", "Ukrainian", "turn 4 message"
    )
    assert len(issues) == 1 and "'Radarish'" in issues[0]
    mixed = script_issues("вона неsucha зручна", "Ukrainian", "message")
    assert "mixing Latin and Cyrillic" in mixed[0] and "'неsucha'" in mixed[0]
    assert (
        script_issues("Ось пароль для Wi-Fi, а це SMS.", "Ukrainian", "message") == []
    )
    assert script_issues(
        "Wi-Fi", "Ukrainian", "display_form"
    )  # not as a vocabulary form


def test_fill_in_blank_blanked_sentence_reconstructed():
    item = {
        "lesson_number": 1,
        "grammar_note": "x",
        "vocabulary_used": [],
        "full_sentence": "Elle a les cheveux bruns et elle est très ______.",
        "answer": "mince",
        "distractor_1": "grand",
        "distractor_2": "petits",
        "translation": "She has brown hair and is very slim.",
        "explanation": "Agreement.",
        "why_wrong_1": "a",
        "why_wrong_2": "b",
    }
    assert "blank_filled" in normalize_exercise("fill_in_blank", item, "French")
    assert item["full_sentence"] == "Elle a les cheveux bruns et elle est très mince."
    issues, row = fill_in_blank_issues(item, "French")
    assert (
        issues == []
        and row["sentence"] == "Elle a les cheveux bruns et elle est très _."
    )


def test_length_tolerance_and_summary_quotes():
    t = {"english": "x", "target": " ".join(["слово"] * 31) + ".", "grammar_note": "g"}
    assert translation_issues(t, "Ukrainian") == []  # 31 words: within tolerance
    t["target"] = " ".join(["слово"] * 40)
    assert any("3-30 words" in i for i in translation_issues(t, "Ukrainian"))
    assert (
        english_issues(
            "A customer politely orders coffee at a café, using 'будь ласка' and 'дякую'.",
            "summary",
            allow_quoted=True,
        )
        == []
    )
    assert english_issues(
        "A customer uses 'будь ласка'.", "summary"
    )  # strict by default
    assert english_issues("Привіт друже", "summary", allow_quoted=True)


def test_repeated_speaker_turns_merged():
    item = {
        "summary": "s",
        "grammar_note": "g",
        "turns": [
            {"speaker": "Olena", "message": "Привіт!", "english": "Hi!"},
            {"speaker": "Taras", "message": "Привіт.", "english": "Hi."},
            {"speaker": "Taras", "message": "Як справи?", "english": "How are you?"},
            {"speaker": "Olena", "message": "Добре.", "english": "Fine."},
            {"speaker": "Taras", "message": "Чудово.", "english": "Great."},
        ],
    }
    assert "turns_merged" in normalize_exercise("conversations", item, "Ukrainian")
    assert [t["speaker"] for t in item["turns"]] == ["Olena", "Taras", "Olena", "Taras"]
    assert item["turns"][1]["message"] == "Привіт. Як справи?"
    assert not any("alternate" in i for i in conversation_issues(item, "Ukrainian"))


def test_hyphenated_compound_one_stress_per_part():
    A = "́"
    it = {
        "lemma": "вай-фай",
        "display_form": "вай-фай",
        "english": "Wi-Fi",
        "part_of_speech": "noun",
        "gender": "masculine",
        "stressed": f"ва{A}й-фа{A}й",
        "example_sentence": "Тут є вай-фай.",
        "example_translation": "There is Wi-Fi here.",
    }
    assert not any("more than one" in i for i in vocab_issues(it, "Ukrainian"))
    it["stressed"] = f"ва{A}й-фа{A}й{A}"
    assert any("more than one" in i for i in vocab_issues(it, "Ukrainian"))
