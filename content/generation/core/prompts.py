# -*- coding: utf-8 -*-
"""
Prompt construction for curriculum-first generation.

Prompts are assembled in a fixed order so that OpenAI-compatible servers with
prefix caching can reuse as much of the prompt as possible between calls:

    1. SYSTEM_PROMPT (identical for every generation call of the whole run:
       role, style guide, all CEFR level descriptors, output rules)
    2. language + level block           (shared by every call for that pair)
    3. topic block + curriculum spine   (shared by every call for that unit)
    4. existing-items dedupe list       (shared by calls of one exercise type)
    5. the task itself                  (exercise type, how many, which lessons)

Stored difficulty strings stay "Beginner"/"Intermediate"/"Advanced" (the app
filters on them); the CEFR mapping below is only used inside prompts.
"""

import json
from typing import Dict, Iterable, List, Optional, Sequence

CEFR = {
    "beginner": (
        "A1-A2",
        "Very common everyday words; short simple sentences (4-10 words); present "
        "tense plus the most frequent past/future forms; polite formulaic phrases; "
        "concrete, familiar situations. No idioms, no subordinate clauses beyond "
        "'because'/'when'.",
    ),
    "intermediate": (
        "B1-B2",
        "Wider everyday and work vocabulary; sentences of 8-18 words with "
        "subordinate clauses; past, future and conditional; opinions, plans, "
        "explanations; common idioms and collocations; register differences.",
    ),
    "advanced": (
        "C1",
        "Rich, precise and idiomatic vocabulary; complex sentences (12-25 words); "
        "full range of tenses and moods (subjunctive, passive, reported speech, "
        "aspect nuances); abstract or nuanced discussion of the topic; natural "
        "native-speaker phrasing and register.",
    ),
}

LANGUAGE_GUIDES = {
    "French": (
        "Write standard metropolitan French with correct accents, elision "
        "(l'eau, j'ai) and French spacing conventions. Nouns in vocabulary lists "
        "always carry their definite article in display_form ('la pomme', 'le "
        "pain', \"l'eau\" -- for l'/les also state the gender). Use 'vous' with "
        "strangers and service staff, 'tu' between friends and family."
    ),
    "Ukrainian": (
        "Write modern standard Ukrainian (not Russian, not surzhyk) in Cyrillic "
        "only. Never use the letters ы, э, ъ, ё. Use correct case endings, verb "
        "aspect pairs and the vocative for direct address where natural. "
        "Vocabulary items need: plain display_form WITHOUT stress marks, a "
        "'stressed' copy with the combining acute U+0301 after the stressed vowel "
        "of every word of 2+ syllables (no stress marks in any other field), and "
        "a terse case/aspect note. Use 'ви' with strangers, "
        "'ти' between friends and family."
    ),
}

SYSTEM_PROMPT = (
    """You are an expert language teacher and materials writer creating content for AHLingo, a mobile language-learning app for English speakers. Every item you write is shown directly to learners, so it must be correct, natural and useful.

Style guide:
- Native-speaker quality: grammatical, idiomatic, natural register; no calques from English.
- Practical, concrete, culturally authentic situations; names typical for the language's country.
- English text (translations, glosses, notes) is natural, accurate and complete.
- Every item is distinct: vary situations, vocabulary, sentence structure and speakers.
- Never invent words; never mix languages inside a target-language field.
- Respect the requested level strictly (see CEFR descriptors) and the lesson's grammar focus.

CEFR level descriptors:
- Beginner = A1-A2: """
    + CEFR["beginner"][1]
    + """
- Intermediate = B1-B2: """
    + CEFR["intermediate"][1]
    + """
- Advanced = C1: """
    + CEFR["advanced"][1]
    + """

Output rules: reply with a single JSON object matching the provided schema exactly. Fill every field. Do not add commentary."""
)


VALIDATOR_SYSTEM_PROMPT = (
    """You are a meticulous native-speaker reviewer of language-learning content for English-speaking learners. You review items written by another author and decide whether each one can be shipped to learners as-is.

Be strict about: grammar and spelling (including accents/diacritics and case endings), whether the target language is really the stated language (e.g. Ukrainian not Russian), translation accuracy in both directions, natural idiomatic phrasing, level appropriateness, and (for fill-in-the-blank) whether exactly one option fits. Do not penalise stylistic choices that are correct. For each problem, write a concrete issue that tells the author exactly what to fix.

Scoring: 9-10 excellent, 7-8 good with at most trivial issues, 5-6 usable but flawed, 1-4 wrong or misleading. Mark acceptable=false for any factual/grammatical error, a wrong translation, ambiguity, or wrong language.

CEFR level descriptors:
- Beginner = A1-A2: """
    + CEFR["beginner"][1]
    + """
- Intermediate = B1-B2: """
    + CEFR["intermediate"][1]
    + """
- Advanced = C1: """
    + CEFR["advanced"][1]
    + """

Reply with a single JSON object matching the provided schema, one verdict per item, in order."""
)


def level_block(language: str, level: str) -> str:
    cefr, _ = CEFR[level.lower()]
    guide = LANGUAGE_GUIDES.get(language, f"Write natural, standard {language}.")
    return (
        f"## Target language and level\nLanguage: {language}\n"
        f"Level: {level.capitalize()} (CEFR {cefr})\n{guide}\n"
    )


def topic_block(topic: str) -> str:
    return f"\n## Topic\n{topic}\n"


def render_spine(lessons: Sequence[Dict], language: str) -> str:
    """Compact rendering of the curriculum (shared prefix for exercise calls)."""
    lines = ["\n## Curriculum for this topic"]
    for lesson in lessons:
        vocab = "; ".join(
            f"{v['display_form']} = {v['english']}"
            for v in lesson.get("vocabulary", [])
        )
        lines.append(
            f"Lesson {lesson['lesson_number']}: {lesson['title']}\n"
            f"  Situation: {lesson['scenario']}\n"
            f"  Grammar focus: {lesson['grammar_focus']}\n"
            f"  Vocabulary: {vocab}"
        )
    return "\n".join(lines) + "\n"


def render_existing(
    label: str, texts: Sequence[str], limit: Optional[int] = None
) -> str:
    texts = list(texts)[:limit] if limit else list(texts)
    if not texts:
        return ""
    body = "\n".join(f"- {t}" for t in texts)
    return (
        f"\n## Already in the app ({label}) -- do NOT repeat or closely paraphrase these\n"
        f"{body}\n"
    )


TYPE_INSTRUCTIONS = {
    "conversations": (
        "Write one conversation per lesson listed below. Each conversation: 4-8 "
        "turns between two speakers with typical first names for the language "
        "(never 'A'/'B' or roles) who alternate, set in that lesson's "
        "situation, naturally using several of that lesson's vocabulary items "
        "and its grammar focus. Each turn has the target-language message and "
        "its natural English translation. Give a one-sentence English summary "
        "and a short grammar_note."
    ),
    "translations": (
        "Write one sentence-translation exercise per lesson listed below: an "
        "English sentence and its natural, idiomatic target-language "
        "translation. The target sentence must use at least one of that "
        "lesson's vocabulary items and illustrate its grammar focus. Mix "
        "statements, questions and requests across items. Add a short grammar_note."
    ),
    "fill_in_blank": (
        "Write one fill-in-the-blank exercise per lesson listed below. Give the "
        "COMPLETE target-language sentence (full_sentence, with the answer in "
        "place: never write '_' or a blank) and choose 1-3 "
        "consecutive words of it as the answer (a content word or a form that "
        "tests the lesson's grammar focus -- not a name, number, or trivial "
        "article). The answer must occur exactly once in the sentence and must "
        "be a whole word, not part of an elided form. Give two distractors of "
        "the same type that are clearly WRONG in this sentence (e.g. wrong "
        "agreement, wrong case, wrong tense, wrong meaning) so that exactly one "
        "option fits (a distractor that is also grammatical and sensible, e.g. "
        "'veux' vs 'voudrais', makes the item ambiguous and invalid); "
        "distractors must not appear in the sentence. Translate "
        "the complete sentence into English, explain in 1-2 short sentences why "
        "the answer is right and in one sentence each why each distractor is "
        "wrong, and add a short grammar_note."
    ),
}


def lessons_task_block(exercise_type: str, lessons: Sequence[Dict]) -> str:
    nums = ", ".join(str(l["lesson_number"]) for l in lessons)
    n = len(lessons)
    return (
        f"\n## Task\n{TYPE_INSTRUCTIONS[exercise_type]}\n\n"
        f"Produce exactly {n} item(s), one for each of these lessons, in this "
        f"order: {nums}. Set lesson_number accordingly and list the lesson "
        f"vocabulary lemmas you used in vocabulary_used."
    )


def all_types_task_block(lessons: Sequence[Dict]) -> str:
    nums = ", ".join(str(l["lesson_number"]) for l in lessons)
    return (
        "\n## Task\nFor EACH lesson listed below write one conversation, one "
        "translation and one fill-in-the-blank exercise.\n\nConversations: "
        + TYPE_INSTRUCTIONS["conversations"]
        + "\n\nTranslations: "
        + TYPE_INSTRUCTIONS["translations"]
        + "\n\nFill-in-the-blank: "
        + TYPE_INSTRUCTIONS["fill_in_blank"]
        + f"\n\nLessons, in order: {nums}. Each list must contain exactly "
        f"{len(lessons)} items in that lesson order."
    )


def spine_task_block(
    lesson_numbers: Sequence[int], vocab_per_lesson: int, total_lessons: int
) -> str:
    nums = ", ".join(str(n) for n in lesson_numbers)
    return (
        "\n## Task\nDesign the curriculum for this topic at this level: a "
        f"sequence of {total_lessons} short lessons that build on each other "
        "(earlier lessons simpler and more essential). Now write lesson(s) "
        f"{nums}. For each lesson give an English title, the concrete real-life "
        "situation it practises, ONE specific grammar focus suited to the level, "
        f"and exactly {vocab_per_lesson} NEW vocabulary items that a learner "
        "needs in that situation (mostly nouns and verbs, some adjectives / "
        "useful phrases; no item may repeat another lesson's item or an item "
        "already in the app). Each vocabulary item includes a short example "
        "sentence using it. Gender is given for nouns only ('none' for every "
        "other part of speech); the English gloss is English words only."
    )


def vocab_topup_block(lesson: Dict, n: int, have: Sequence[Dict]) -> str:
    """Ask for ``n`` more vocabulary items for one existing lesson."""
    known = (
        "; ".join(f"{v['display_form']} = {v['english']}" for v in have) or "(none yet)"
    )
    return (
        f"\n## Task\nLesson {lesson['lesson_number']} (\"{lesson.get('title', '')}\") needs "
        f"more vocabulary. Situation: {lesson.get('scenario', '')} Grammar focus: "
        f"{lesson.get('grammar_focus', '')}\nIt already has: {known}\n"
        f"Write exactly {n} NEW vocabulary item(s) a learner needs in this situation "
        "(mostly nouns and verbs), each different from the words above, from every "
        "other lesson and from the items already in the app. Each item includes a "
        "short example sentence using it. Gender is given for nouns only ('none' "
        "otherwise); the English gloss is English words only."
    )


def repair_block(exercise_type: str, failed: Sequence[Dict]) -> str:
    """Repair turn: failed items + their issues, asking for corrected versions."""
    payload = [{"item": f["item"], "problems": f["issues"]} for f in failed]
    what = "vocabulary item" if exercise_type == "vocabulary" else "exercise"
    return (
        f"\n## Repair task\nThe following {what}(s) were rejected by review. "
        "Write a corrected or replacement version of each one that fixes every "
        "listed problem, keeps the same lesson_number (and lesson topic), and "
        "does not repeat existing items. Return them in the same order. Put only "
        "the content itself in each field: never write notes, explanations of your "
        "changes or alternatives inside a field.\n"
        + json.dumps(payload, ensure_ascii=False, indent=1)
    )


# --------------------------------------------------------------------------
# Validation rendering
# --------------------------------------------------------------------------
VALIDATION_CRITERIA = {
    "vocabulary": (
        "Each item is a vocabulary card. Check: the word is real and correct "
        "{language}; display_form/gender/plural are right (French nouns carry the "
        "correct article); the English gloss is accurate; the example sentence is "
        "correct and natural and its translation accurate. It should be relevant "
        "to the topic and level. Judge acceptable/score on these core points. "
        "Gender is only shown for nouns (other parts of speech have none). "
        "For Ukrainian, ALSO judge separately (do not let them decide "
        "acceptable, and do not list them as issues): stress_correct (is the "
        "U+0301 stress mark on the right vowel? false if wrong or unsure; "
        "one-syllable words carry no mark) and case_note_correct."
    ),
    "conversations": (
        "Each item is a dialogue. Check grammar and naturalness of every "
        "{language} line, that each English line translates its line accurately, "
        "that the dialogue is coherent and realistic, the summary matches, and "
        "the level fits."
    ),
    "translations": (
        "Each item is an English sentence with its {language} translation. Check "
        "that the {language} is grammatical, natural and idiomatic, that the "
        "meaning matches exactly (tense, number, formality), and the level fits."
    ),
    "fill_in_blank": (
        "Each item is a {language} sentence with one blank and three options. "
        "Check the sentence with the correct answer is grammatical and natural, "
        "the English translation matches it, the correct answer fits, and BOTH "
        "wrong options are clearly incorrect in this sentence (if either wrong "
        "option could also be correct, set unambiguous=false and acceptable=false). "
        "Also check the explanations are accurate."
    ),
}


def render_item_for_validation(exercise_type: str, item: Dict, language: str) -> str:
    if exercise_type == "vocabulary":
        pos = item.get("part_of_speech")
        gender = item.get("gender")
        tag = (
            f"{pos}, {gender}"
            if pos == "noun" and gender not in (None, "", "none")
            else f"{pos}"
        )
        parts = [f"{item['display_form']} ({tag}) = {item['english']}"]
        if item.get("plural"):
            parts.append(f"plural: {item['plural']}")
        if item.get("stressed") and "\u0301" in item["stressed"]:
            parts.append(f"stressed: {item['stressed']}")
        if item.get("case_government"):
            parts.append(f"case note: {item['case_government']}")
        parts.append(
            f"example: {item.get('example_sentence')} = {item.get('example_translation')}"
        )
        return "\n   ".join(parts)
    if exercise_type == "conversations":
        lines = [f"Summary: {item['summary']}"]
        for t in item["turns"]:
            lines.append(f"{t['speaker']}: {t['message']}  [EN: {t['english']}]")
        return "\n   ".join(lines)
    if exercise_type == "translations":
        return f"English: {item['english']}\n   {language}: {item['target']}"
    if exercise_type == "fill_in_blank":
        sentence = item.get("sentence") or item["full_sentence"]
        return (
            f"Sentence: {sentence}\n   Correct answer: {item.get('correct_answer') or item.get('answer')}\n"
            f"   Wrong options: {item.get('incorrect_1') or item.get('distractor_1')} | "
            f"{item.get('incorrect_2') or item.get('distractor_2')}\n"
            f"   English: {item['translation']}\n"
            f"   Explanation: {item.get('explanation', '')} / {item.get('why_wrong_1', '')} / {item.get('why_wrong_2', '')}"
        )
    raise ValueError(exercise_type)


def validation_user_prompt(
    exercise_type: str, language: str, level: str, topic: str, rendered: Sequence[str]
) -> str:
    cefr, _ = CEFR[level.lower()]
    items = "\n".join(f"{i}. {text}" for i, text in enumerate(rendered, 1))
    return (
        f"Language: {language}\nLevel: {level.capitalize()} (CEFR {cefr})\n"
        f"Topic: {topic}\n\n"
        + VALIDATION_CRITERIA[exercise_type].format(language=language)
        + f"\n\nItems to review ({len(rendered)}):\n{items}\n\n"
        f"Return exactly {len(rendered)} verdicts, index 1 to {len(rendered)}."
    )
