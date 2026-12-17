# -*- coding: utf-8 -*-
"""
Pydantic models for curriculum-first, batched generation.

These models are the JSON schemas handed to the LLM (constrained decoding via
``response_format: json_schema``), so field names, descriptions and bounds
directly shape the output. Keep them simple (no regex patterns) so any
grammar-constrained backend can compile them.

Language-specific fields (French articles / gender, Ukrainian stress marks,
transliteration, case government) are added by the ``*_model(language)``
factories so each language only pays for the fields it needs.
"""

from functools import lru_cache
from typing import List, Literal, Optional, Type

from pydantic import BaseModel, ConfigDict, Field, create_model, field_validator

PartOfSpeech = Literal[
    "noun",
    "verb",
    "adjective",
    "adverb",
    "pronoun",
    "preposition",
    "conjunction",
    "numeral",
    "phrase",
    "other",
]
Gender = Literal["masculine", "feminine", "neuter", "plural_only", "none"]


# Hard character caps advertised in the JSON schema only ("maxLength"; NOT
# enforced by Pydantic, so an over-long reply is never a parse failure).
# Measured on the oMLX server: constrained decoding honours maxLength (and
# integer maximum), cutting the string mid-word at the cap. So the caps are
# generous backstops (2-4x a normal value) that stop runaway commentary in a
# field; the word limits proper are applied in code (checks.trim_sentences /
# the deterministic checks). Servers that reject the keyword: set
# llm.<role>.schema_length_limits = false (the client strips it).
def _cap(n: int) -> dict:
    return {"maxLength": n}


def _strip(v):
    return v.strip() if isinstance(v, str) else v


class _Base(BaseModel):
    model_config = ConfigDict(extra="ignore")

    @field_validator("*", mode="before")
    @classmethod
    def _strip_strings(cls, v):
        return _strip(v)


# --------------------------------------------------------------------------
# Vocabulary / curriculum spine
# --------------------------------------------------------------------------
class VocabItemBase(_Base):
    lemma: str = Field(
        ...,
        description="Dictionary form in the target language, WITHOUT article and "
        "WITHOUT stress marks (e.g. 'pomme', 'яблуко', 'aller').",
        json_schema_extra=_cap(80),
    )
    display_form: str = Field(
        ...,
        description="The form the learner sees and matches in the pairs game. "
        "French nouns include the definite article ('la pomme', 'le pain', "
        '"l\'eau" plus gender noted separately); Ukrainian is the plain '
        "dictionary form with NO stress marks.",
        json_schema_extra=_cap(100),
    )
    english: str = Field(
        ...,
        description="Short English gloss only, e.g. 'apple', 'to go' (English words "
        "only: no target-language words, usage notes or examples)",
        json_schema_extra=_cap(100),
    )
    part_of_speech: PartOfSpeech
    gender: Gender = Field(
        ...,
        description="Grammatical gender, ONLY for nouns; 'none' for every other "
        "part of speech (verbs, adjectives, adverbs, phrases...)",
    )
    plural: str = Field(
        ...,
        description="Plural form for nouns (with article in French), empty string "
        "for non-nouns or nouns without a plural",
        json_schema_extra=_cap(100),
    )
    example_sentence: str = Field(
        ...,
        description="One short natural example sentence in the target language "
        "(max 15 words)",
        json_schema_extra=_cap(240),
    )
    example_translation: str = Field(
        ...,
        description="English translation of the example sentence: one sentence, no notes",
        json_schema_extra=_cap(240),
    )


class UkrainianVocabExtras(_Base):
    stressed: str = Field(
        ...,
        description="display_form with the stressed vowel of each word of 2+ "
        "syllables marked by the combining acute accent U+0301 placed right "
        "AFTER the vowel (e.g. 'молоко́', 'я́блуко'). One-syllable words need no mark.",
        json_schema_extra=_cap(120),
    )
    case_government: str = Field(
        ...,
        description="Terse grammar note. Nouns: 'gen. sg. <form>'. Verbs: aspect "
        "and governed case, e.g. 'impf.; + acc.' or 'pf. (impf. замовляти); + acc.'. "
        "Prepositions: governed case, e.g. '+ gen.'. Otherwise empty string.",
        json_schema_extra=_cap(120),
    )


@lru_cache(maxsize=None)
def vocab_item_model(language: str) -> Type[BaseModel]:
    if language == "Ukrainian":
        return create_model(
            "UkrainianVocabItem", __base__=(VocabItemBase, UkrainianVocabExtras)
        )
    return VocabItemBase


@lru_cache(maxsize=None)
def lesson_plan_model(language: str, vocab_per_lesson: int) -> Type[BaseModel]:
    VocabItem = vocab_item_model(language)
    return create_model(
        f"{language}LessonPlan",
        __base__=_Base,
        lesson_number=(int, Field(..., description="1-based lesson number")),
        title=(str, Field(..., description="Short English lesson title")),
        scenario=(
            str,
            Field(
                ...,
                description="One English sentence describing the concrete "
                "real-life situation this lesson practises",
            ),
        ),
        grammar_focus=(
            str,
            Field(
                ...,
                description="The one grammar point this lesson practises "
                "(English, specific, level-appropriate)",
            ),
        ),
        vocabulary=(
            List[VocabItem],
            Field(
                ...,
                min_length=vocab_per_lesson,
                max_length=vocab_per_lesson,
                description=f"Exactly {vocab_per_lesson} NEW vocabulary items for "
                "this lesson, not repeated from other lessons",
            ),
        ),
    )


@lru_cache(maxsize=None)
def spine_model(
    language: str, n_lessons: int, vocab_per_lesson: int
) -> Type[BaseModel]:
    Lesson = lesson_plan_model(language, vocab_per_lesson)
    return create_model(
        f"{language}Curriculum{n_lessons}",
        __base__=_Base,
        lessons=(List[Lesson], Field(..., min_length=n_lessons, max_length=n_lessons)),
    )


@lru_cache(maxsize=None)
def vocab_batch_model(language: str, n: int) -> Type[BaseModel]:
    """Used to repair individual vocabulary items."""
    return create_model(
        f"{language}VocabBatch{n}",
        __base__=_Base,
        items=(
            List[vocab_item_model(language)],
            Field(..., min_length=n, max_length=n),
        ),
    )


# --------------------------------------------------------------------------
# Exercise items
# --------------------------------------------------------------------------
class _ExerciseCommon(_Base):
    lesson_number: int = Field(..., description="Lesson this exercise belongs to")
    grammar_note: str = Field(
        ...,
        description="One or two short English sentences explaining the key grammar "
        "point the exercise demonstrates",
        json_schema_extra=_cap(500),
    )
    vocabulary_used: List[str] = Field(
        ...,
        description="Lemmas from this lesson's vocabulary list that appear in the exercise",
    )


class ConversationTurn(_Base):
    speaker: str = Field(
        ..., description="Speaker's first name", json_schema_extra=_cap(40)
    )
    message: str = Field(
        ...,
        description="What the speaker says, in the target language",
        json_schema_extra=_cap(500),
    )
    english: str = Field(
        ...,
        description="Natural English translation of the message (English only)",
        json_schema_extra=_cap(500),
    )


class ConversationItem(_ExerciseCommon):
    summary: str = Field(
        ...,
        description="One-sentence English summary of what happens in the dialogue",
        json_schema_extra=_cap(300),
    )
    turns: List[ConversationTurn] = Field(..., min_length=4, max_length=10)


class TranslationItem(_ExerciseCommon):
    english: str = Field(
        ..., description="The English sentence", json_schema_extra=_cap(300)
    )
    target: str = Field(
        ...,
        description="Natural, idiomatic translation in the target language (max 30 words)",
        json_schema_extra=_cap(400),
    )


class FillInBlankItem(_ExerciseCommon):
    full_sentence: str = Field(
        ...,
        description="The COMPLETE target-language sentence with the answer in place "
        "(no blank, no underscore). The code removes the answer to make the blank.",
        json_schema_extra=_cap(300),
    )
    answer: str = Field(
        ...,
        description="The word(s) to blank out: 1-3 words copied EXACTLY from "
        "full_sentence, occurring exactly once in it",
        json_schema_extra=_cap(60),
    )
    distractor_1: str = Field(
        ...,
        description="Wrong option: same part of speech, plausible-looking, but "
        "clearly incorrect in this sentence; never the answer itself",
        json_schema_extra=_cap(60),
    )
    distractor_2: str = Field(
        ...,
        description="Second wrong option, different from the first",
        json_schema_extra=_cap(60),
    )
    translation: str = Field(
        ...,
        description="Complete English translation of full_sentence (no blanks)",
        json_schema_extra=_cap(300),
    )
    explanation: str = Field(
        ...,
        description="English, 1-2 short sentences: why the answer is correct in this sentence",
        json_schema_extra=_cap(500),
    )
    why_wrong_1: str = Field(
        ...,
        description="English, one short sentence: why distractor_1 is wrong here",
        json_schema_extra=_cap(400),
    )
    why_wrong_2: str = Field(
        ...,
        description="English, one short sentence: why distractor_2 is wrong here",
        json_schema_extra=_cap(400),
    )


ITEM_MODELS = {
    "conversations": ConversationItem,
    "translations": TranslationItem,
    "fill_in_blank": FillInBlankItem,
}


@lru_cache(maxsize=None)
def exercise_batch_model(exercise_type: str, n: int) -> Type[BaseModel]:
    item = ITEM_MODELS[exercise_type]
    return create_model(
        f"{item.__name__}Batch{n}",
        __base__=_Base,
        items=(List[item], Field(..., min_length=n, max_length=n)),
    )


@lru_cache(maxsize=None)
def all_types_batch_model(n_lessons: int) -> Type[BaseModel]:
    """One call producing every exercise type for ``n_lessons`` lessons."""
    return create_model(
        f"AllTypesBatch{n_lessons}",
        __base__=_Base,
        conversations=(
            List[ConversationItem],
            Field(..., min_length=n_lessons, max_length=n_lessons),
        ),
        translations=(
            List[TranslationItem],
            Field(..., min_length=n_lessons, max_length=n_lessons),
        ),
        fill_in_blank=(
            List[FillInBlankItem],
            Field(..., min_length=n_lessons, max_length=n_lessons),
        ),
    )


# --------------------------------------------------------------------------
# Batched validation
# --------------------------------------------------------------------------
# Field ORDER matters: with constrained decoding the model writes fields in
# schema order, so it must list the issues and answer the specific checks
# (stress, case note, ambiguity) BEFORE committing to score/acceptable.
# Pydantic appends subclass fields, so each verdict declares its full order.
_INDEX = (int, Field(..., description="The item number as shown in the list"))
_ISSUES = (
    List[str],
    Field(
        ...,
        description="Concrete problems found (wrong word, grammar error, unnatural "
        "phrasing, ambiguity, wrong level...). Empty list if none.",
    ),
)
_SCORE = (int, Field(..., ge=1, le=10, description="Overall quality 1-10"))
_ACCEPTABLE = (
    bool,
    Field(..., description="true only if the item can be shipped to learners as-is"),
)

ItemVerdict = create_model(
    "ItemVerdict",
    __base__=_Base,
    index=_INDEX,
    issues=_ISSUES,
    score=_SCORE,
    acceptable=_ACCEPTABLE,
)

UkrainianVocabVerdict = create_model(
    "UkrainianVocabVerdict",
    __base__=_Base,
    index=_INDEX,
    issues=_ISSUES,
    stress_correct=(
        bool,
        Field(
            ...,
            description="true if the stress mark in 'stressed' is on the correct vowel; "
            "false if wrong or if you are not sure",
        ),
    ),
    case_note_correct=(
        bool,
        Field(..., description="true if the case/aspect note is correct (or empty)"),
    ),
    score=_SCORE,
    acceptable=_ACCEPTABLE,
)

FillInBlankVerdict = create_model(
    "FillInBlankVerdict",
    __base__=_Base,
    index=_INDEX,
    issues=_ISSUES,
    unambiguous=(
        bool,
        Field(
            ...,
            description="true only if exactly one option fits the blank; false if a "
            "distractor could also be correct",
        ),
    ),
    score=_SCORE,
    acceptable=_ACCEPTABLE,
)


@lru_cache(maxsize=None)
def verdict_batch_model(
    exercise_type: str, n: int, language: str = ""
) -> Type[BaseModel]:
    if exercise_type == "fill_in_blank":
        verdict = FillInBlankVerdict
    elif exercise_type == "vocabulary" and language == "Ukrainian":
        verdict = UkrainianVocabVerdict
    else:
        verdict = ItemVerdict
    return create_model(
        f"{verdict.__name__}Batch{n}",
        __base__=_Base,
        verdicts=(List[verdict], Field(..., min_length=n, max_length=n)),
    )
