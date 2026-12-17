"""Pronunciation-audio packs: key contract, text collection, rendering cache and
pack writing. Offline; synthesis is faked, so the "audio" extra isn't needed."""

import hashlib
import sqlite3

import pytest

from generation.core import audio_packs as ap
from generation.core.audio_key import audio_key, norm

S = "́"

# Shared with ahlingo_app: the app must produce the same keys.
KEY_VECTORS = {
    "Приві́т,  як справи?": "Привіт, як справи?",
    " Bonjour ! ": "Bonjour !",
}


# -- key -------------------------------------------------------------------


@pytest.mark.parametrize("text,normed", KEY_VECTORS.items())
def test_key_vectors(text, normed):
    assert norm(text) == normed
    assert audio_key(text) == hashlib.sha256(normed.encode("utf-8")).hexdigest()[:32]
    assert len(audio_key(text)) == 32


def test_key_vector_values():
    assert audio_key("Приві́т,  як справи?") == "8c1f507cc4f6f1ad11c6e1c3a3cff370"
    assert audio_key(" Bonjour ! ") == "bc7444869484dd1ed34bfc4465724b88"


def test_norm_nfc_before_stress_removal():
    # A decomposed é composes first, so only real stress marks are removed.
    assert norm("café") == "café"
    assert norm("кни" + S + "жка") == "книжка"
    assert norm("a\t\n b  c") == "a b c"
    assert audio_key("Приві" + S + "т") == audio_key("Привіт")


# -- collection --------------------------------------------------------------


def make_db(path):
    c = sqlite3.connect(path)
    c.executescript(
        """
        CREATE TABLE languages(id INTEGER PRIMARY KEY, language TEXT, code TEXT);
        CREATE TABLE exercises_info(id INTEGER PRIMARY KEY, language_id INT, exercise_type TEXT, lesson_id TEXT);
        CREATE TABLE vocabulary(id INTEGER PRIMARY KEY, stressed TEXT);
        CREATE TABLE pair_exercises(id INTEGER PRIMARY KEY, exercise_id INT, language_1_content TEXT,
            language_2_content TEXT, language_2_stressed TEXT, vocabulary_id INT);
        CREATE TABLE translation_exercises(id INTEGER PRIMARY KEY, exercise_id INT, language_2_content TEXT);
        CREATE TABLE fill_in_blank_exercises(id INTEGER PRIMARY KEY, exercise_id INT, sentence TEXT,
            correct_answer TEXT);
        CREATE TABLE conversation_exercises(id INTEGER PRIMARY KEY, exercise_id INT, conversation_order INT,
            speaker TEXT, message TEXT);
        INSERT INTO languages VALUES (1, 'French', 'fr'), (2, 'Ukrainian', 'uk');
        INSERT INTO exercises_info VALUES
            (1, 2, 'pairs', 'uk-beginner-family-L01'),
            (2, 2, 'translation', 'uk-beginner-family-L01'),
            (3, 2, 'fill_in_blank', 'uk-beginner-family-L02'),
            (4, 2, 'conversation', 'uk-beginner-family-L02'),
            (5, 1, 'conversation', 'fr-beginner-food-L10'),
            (6, 2, 'pairs', 'uk-advanced-travel-L01');
        INSERT INTO vocabulary VALUES (1, 'кни́жка');
        INSERT INTO pair_exercises VALUES
            (1, 1, 'mother', 'мама', 'ма́ма', NULL),
            (2, 1, 'book', 'книжка', NULL, 1),
            (3, 1, 'internet', 'інтернет', 'Інтерне́т', NULL),
            (4, 1, 'map', 'мапа', 'ка́рта', NULL),
            (5, 6, 'mother', 'мама', 'ма́ма', NULL);
        INSERT INTO translation_exercises VALUES (1, 2, '  Це моя мама.  ');
        INSERT INTO fill_in_blank_exercises VALUES (1, 3, 'Я _ книжку, а ти _ ні.', 'читаю');
        INSERT INTO conversation_exercises VALUES
            (1, 4, 1, 'Олена', 'Привіт!'),
            (2, 4, 2, 'Петро', 'Добрий день.'),
            (3, 4, 3, 'Олена', 'Як справи?'),
            (4, 4, 4, 'Ірина', 'Чудово.'),
            (5, 4, 5, 'Тарас', 'Мама вдома.'),
            (6, 5, 1, 'Paul', 'Bonjour !'),
            (7, 5, 2, 'Marie', 'Salut.');
        """
    )
    c.commit()
    c.close()


@pytest.fixture
def db(tmp_path):
    p = tmp_path / "gen.db"
    make_db(p)
    return p


def clips_by_text(unit):
    return {c.text: c for c in unit.clips}


def test_unit_ids_and_filter(db):
    units = ap.collect_units(db)
    assert sorted(units) == ["fr", "uk"]
    assert [u.unit_id for u in units["uk"]] == [
        "uk-advanced-travel",
        "uk-beginner-family",
    ]
    assert [u.unit_id for u in units["fr"]] == ["fr-beginner-food"]
    assert list(ap.collect_units(db, ["Ukrainian"])) == ["uk"]
    assert (
        ap.unit_id_for_lesson("fr-beginner-food-drinks-and-restaurants-L03")
        == "fr-beginner-food-drinks-and-restaurants"
    )


def test_fill_in_blank_fills_first_blank_only():
    assert ap.fill_blank_sentence("Je _ du pain.", "mange") == "Je mange du pain."
    assert (
        ap.fill_blank_sentence("Я _ книжку, а ти _ ні.", "читаю")
        == "Я читаю книжку, а ти _ ні."
    )
    assert ap.fill_blank_sentence("no blank", "x") == "no blank"


def test_collected_texts(db):
    unit = {u.unit_id: u for u in ap.collect_units(db)["uk"]}["uk-beginner-family"]
    t = clips_by_text(unit)
    # pairs: DB stress (pair column, then vocabulary), case taken from the display text
    assert t["мама"].synth_text == "ма́ма" and t["мама"].stress_from_db
    assert t["книжка"].synth_text == "кни́жка"
    assert t["інтернет"].synth_text == "інтерне́т"
    assert (
        t["мапа"].synth_text == "мапа" and not t["мапа"].stress_from_db
    )  # stressed copy is another word
    # translation trimmed; fill-in-blank filled
    assert "Це моя мама." in t
    assert "Я читаю книжку, а ти _ ні." in t
    assert {c.kind for c in unit.clips} == {
        "pairs",
        "translation",
        "fill_in_blank",
        "conversation",
    }
    assert all(c.key == audio_key(c.text) for c in unit.clips)


def test_conversation_speaker_alternation(db):
    unit = {u.unit_id: u for u in ap.collect_units(db)["uk"]}["uk-beginner-family"]
    t = clips_by_text(unit)
    assert t["Привіт!"].speaker_slot == 0  # Олена
    assert t["Добрий день."].speaker_slot == 1  # Петро
    assert t["Як справи?"].speaker_slot == 0  # Олена again
    assert t["Чудово."].speaker_slot == 0  # third speaker
    assert t["Мама вдома."].speaker_slot == 1  # fourth speaker
    assert ap.speaker_slots(["a", "b", "a", "c", "d", "e"]) == {
        "a": 0,
        "b": 1,
        "c": 0,
        "d": 1,
        "e": 0,
    }


def test_dedupe_within_unit_only(db):
    units = {u.unit_id: u for u in ap.collect_units(db)["uk"]}
    assert sum(c.text == "мама" for c in units["uk-beginner-family"].clips) == 1
    assert [c.text for c in units["uk-advanced-travel"].clips] == ["мама"]


# -- rendering + cache ----------------------------------------------------------


class FakeBackend(ap.VoiceBackend):
    voice_id = "fake:v1"
    speakers = ["anna", "boris"]

    def prepare(self, texts, cache=None):
        return [t.upper() for t in texts]


def test_render_uses_speakers_and_cache(db, tmp_path):
    units = ap.collect_units(db)["uk"]
    calls = []

    def produce(text, speaker):
        calls.append((text, speaker))
        return f"{speaker}:{text}".encode(), len(text) * 10

    cache = ap.AudioCache(tmp_path / "cache")
    clips, stats = ap.render_units(
        units, FakeBackend(), produce, "fmt1", cache, workers=2
    )
    n = sum(len(u.clips) for u in units)
    assert len(clips) == n and not stats.failed
    # "мама" in two units shares one synthesis
    assert stats.synthesised == len(calls) == n - 1
    fam = {c.text: c for c in units[1].clips}
    assert (
        clips[("uk-beginner-family", fam["Добрий день."].key)][0]
        == "boris:ДОБРИЙ ДЕНЬ.".encode()
    )
    assert (
        clips[("uk-beginner-family", fam["Привіт!"].key)][0] == "anna:ПРИВІТ!".encode()
    )

    calls.clear()
    clips2, stats2 = ap.render_units(units, FakeBackend(), produce, "fmt1", cache)
    assert calls == [] and stats2.cached == n - 1 and clips2 == clips
    # a different format (or voice) misses the cache
    ap.render_units(units, FakeBackend(), produce, "fmt2", cache)
    assert len(calls) == n - 1
    cache.close()


def test_render_reports_failures(db):
    units = ap.collect_units(db)["fr"]

    def produce(text, speaker):
        if text == "Salut.":
            raise RuntimeError("boom")
        return b"x", 1

    class B(ap.VoiceBackend):
        voice_id, speakers = "b", ["v"]

    clips, stats = ap.render_units(units, B(), produce, "f", None)
    assert stats.failed == ["Salut."] and len(clips) == 1


# -- packs --------------------------------------------------------------------


ROWS = [
    (audio_key("Bonjour !"), "Bonjour !", 900, b"\x1aE\xdf\xa3one"),
    (audio_key("Salut."), "Salut.", 700, b"\x1aE\xdf\xa3two"),
]


def test_write_pack_schema_and_name(tmp_path):
    out = tmp_path / "fr"
    info = ap.write_pack(
        out, "fr", "fr-beginner-food", "kokoro ff_siwis", "audio/webm", ROWS
    )
    data = info.path.read_bytes()
    assert (
        info.file == f"fr-beginner-food-{hashlib.sha256(data).hexdigest()[:12]}.sqlite"
    )
    assert (
        info.sha256 == hashlib.sha256(data).hexdigest()
        and info.size == len(data)
        and info.items == 2
    )
    c = sqlite3.connect(info.path)
    assert dict(c.execute("SELECT k, v FROM meta")) == {
        "lang": "fr",
        "unit": "fr-beginner-food",
        "voice": "kokoro ff_siwis",
        "mime": "audio/webm",
        "format_version": "1",
    }
    cols = [(r[1], r[2], r[3], r[5]) for r in c.execute("PRAGMA table_info(audio)")]
    assert cols == [
        ("key", "TEXT", 0, 1),
        ("text", "TEXT", 1, 0),
        ("dur_ms", "INTEGER", 1, 0),
        ("data", "BLOB", 1, 0),
    ]
    assert c.execute(
        "SELECT dur_ms, data FROM audio WHERE key=?", (audio_key(" Bonjour ! "),)
    ).fetchone() == (900, b"\x1aE\xdf\xa3one")
    c.close()
    assert ap.read_pack(info.path).id == "fr-beginner-food"


def test_pack_name_stable_and_replaced(tmp_path):
    out = tmp_path / "fr"
    a = ap.write_pack(out, "fr", "fr-beginner-food", "v", "audio/webm", ROWS)
    b = ap.write_pack(
        out, "fr", "fr-beginner-food", "v", "audio/webm", list(reversed(ROWS))
    )
    assert a.file == b.file and a.sha256 == b.sha256
    # a unit whose id extends another's is left alone
    other = ap.write_pack(
        out, "fr", "fr-beginner-food-and-drink", "v", "audio/webm", ROWS[:1]
    )
    c = ap.write_pack(out, "fr", "fr-beginner-food", "v", "audio/webm", ROWS[:1])
    assert c.file != a.file
    assert sorted(p.name for p in out.iterdir()) == sorted([c.file, other.file])


def test_manifest_and_verify(db, tmp_path):
    out = tmp_path / "audio"
    units = ap.collect_units(db)
    fr = units["fr"][0]
    ap.write_pack(
        out / "fr",
        "fr",
        fr.unit_id,
        "kokoro ff_siwis",
        "audio/webm",
        [(c.key, c.text, 100, b"x") for c in fr.clips],
    )
    section = ap.audio_manifest(out, "Dr-Hughes/ahlingo")
    assert list(section) == ["fr"]
    s = section["fr"]
    assert s["voice"] == "kokoro ff_siwis" and s["mime"] == "audio/webm"
    (p,) = s["packs"]
    assert p["id"] == "fr-beginner-food" and p["items"] == 2
    assert (
        p["url"]
        == f"https://github.com/Dr-Hughes/ahlingo/releases/download/audio-fr/{p['file']}"
    )
    assert s["total_size"] == p["size"]
    assert ap.verify_packs(units["fr"], out / "fr") == {}
    missing = ap.verify_packs(units["uk"], out / "uk")
    assert set(missing) == {"uk-advanced-travel", "uk-beginner-family"}
