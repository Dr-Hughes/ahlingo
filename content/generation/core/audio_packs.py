"""Pronunciation-audio packs for the app.

One pack per unit (language x level x topic): a small SQLite file holding an
Opus/WebM clip for every target-language text the app speaks in that unit.

    audio(key TEXT PRIMARY KEY, text TEXT NOT NULL, dur_ms INTEGER NOT NULL, data BLOB NOT NULL)
    meta(k TEXT PRIMARY KEY, v TEXT)   -- lang, unit, voice, mime, format_version

``key`` is ``audio_key(text)`` (see audio_key.py), where ``text`` is the
display text the app passes to ``speak()``. Packs are named
``<unit>-<first 12 hex of the file's sha256>.sqlite``, so an unchanged unit
keeps its file name.

What gets voiced (target language only):
  pairs          pair_exercises.language_2_content (synthesised from the DB stress if any)
  translation    translation_exercises.language_2_content, trimmed
  fill_in_blank  sentence with its first "_" replaced by correct_answer
  conversation   each conversation_exercises.message; the first speaker of a
                 conversation uses voice slot 0, the second slot 1, and further
                 speakers alternate

Synthesis goes through a per-language backend (Kokoro over an OpenAI-style
``/v1/audio/speech`` endpoint; Piper run locally with onnxruntime). Every clip
is trimmed of leading/trailing silence, padded with ``pad_ms`` of silence and
encoded with ffmpeg, then cached by (voice, speaker, format, synthesis text)
under ``~/.cache/ahlingo/audio/`` so a re-run only synthesises new text.

numpy, onnxruntime, ukrainian-word-stress and num2words (the ``audio`` extra)
are imported lazily: collecting texts and writing packs need none of them.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import sqlite3
import subprocess
import tempfile
import threading
import unicodedata
import urllib.request
import wave
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from .audio_key import STRESS_MARK, audio_key, norm

log = logging.getLogger(__name__)

FORMAT_VERSION = "1"
DEFAULT_CACHE_DIR = Path("~/.cache/ahlingo/audio")
_LESSON_SUFFIX = re.compile(r"-L\d+$")
_PACK_NAME = re.compile(r"^(?P<unit>.+)-(?P<hash>[0-9a-f]{12})\.sqlite$")


# --------------------------------------------------------------------------
# Text collection
# --------------------------------------------------------------------------


@dataclass
class Clip:
    key: str
    text: str  # display text (what the app passes to speak())
    synth_text: str  # what the voice reads (may carry U+0301 stress marks)
    kind: str  # pairs | translation | fill_in_blank | conversation
    speaker_slot: int = 0
    stress_from_db: bool = False


@dataclass
class Unit:
    unit_id: str
    lang: str
    clips: List[Clip] = field(default_factory=list)
    _index: Dict[str, int] = field(default_factory=dict, repr=False)

    def add(self, clip: Clip) -> None:
        if not clip.text:
            return
        i = self._index.get(clip.key)
        if i is None:
            self._index[clip.key] = len(self.clips)
            self.clips.append(clip)
            return
        # Same display text seen before: keep the first, but prefer a copy
        # whose stress comes from the DB.
        old = self.clips[i]
        if clip.stress_from_db and not old.stress_from_db:
            old.synth_text, old.stress_from_db = clip.synth_text, True


def unit_id_for_lesson(lesson_id: str) -> str:
    """``fr-beginner-food-L03`` -> ``fr-beginner-food``."""
    return _LESSON_SUFFIX.sub("", lesson_id)


def fill_blank_sentence(sentence: str, answer: str) -> str:
    """The full sentence FillBlank.svelte speaks: the first "_" -> the answer."""
    i = sentence.find("_")
    return sentence if i < 0 else sentence[:i] + answer + sentence[i + 1 :]


def transfer_stress(display: str, stressed: Optional[str]) -> Optional[str]:
    """``display`` with the stress marks of ``stressed`` when both spell the same
    word (ignoring case and stress); otherwise None."""
    if not stressed or STRESS_MARK not in stressed:
        return None
    d = unicodedata.normalize("NFC", display).strip()
    s = unicodedata.normalize("NFC", stressed).strip()
    if d.replace(STRESS_MARK, "").lower() != s.replace(STRESS_MARK, "").lower():
        return None
    out, j = [], 0
    plain_d = d.replace(STRESS_MARK, "")
    for ch in s:
        if ch == STRESS_MARK:
            out.append(ch)
        else:
            out.append(plain_d[j])
            j += 1
    return "".join(out)


def speaker_slots(speakers: Sequence[str]) -> Dict[str, int]:
    """First distinct speaker -> 0, second -> 1, then alternating 0/1."""
    slots: Dict[str, int] = {}
    for s in speakers:
        if s not in slots:
            slots[s] = len(slots) % 2
    return slots


def collect_units(
    db_path: Path | str, languages: Optional[Iterable[str]] = None
) -> Dict[str, List[Unit]]:
    """Texts the app speaks, grouped by language code then unit.

    ``languages`` filters by ``languages.code`` or name (case-insensitive).
    The DB is opened read-only.
    """
    conn = sqlite3.connect(f"file:{Path(db_path)}?mode=ro", uri=True)
    try:
        return _collect(conn, languages)
    finally:
        conn.close()


def _collect(
    conn: sqlite3.Connection, languages: Optional[Iterable[str]]
) -> Dict[str, List[Unit]]:
    wanted = {x.strip().lower() for x in languages} if languages else None
    has_vocab = bool(
        conn.execute("SELECT 1 FROM sqlite_master WHERE name='vocabulary'").fetchone()
    )
    pair_cols = {r[1] for r in conn.execute("PRAGMA table_info(pair_exercises)")}
    result: Dict[str, List[Unit]] = {}

    for lang_id, name, code in conn.execute(
        "SELECT id, language, code FROM languages ORDER BY id"
    ).fetchall():
        if not code:
            continue
        if wanted and code.lower() not in wanted and name.lower() not in wanted:
            continue
        units: Dict[str, Unit] = {}
        skipped = 0

        def unit_for(lesson_id: Optional[str]) -> Optional[Unit]:
            nonlocal skipped
            if not lesson_id:
                skipped += 1
                return None
            uid = unit_id_for_lesson(lesson_id)
            return units.setdefault(uid, Unit(uid, code))

        def add(lesson_id, kind, text, synth=None, slot=0, from_db=False):
            u = unit_for(lesson_id)
            if u is None or text is None:
                return
            display = text
            if not norm(display):
                return
            synth = synth or unicodedata.normalize("NFC", display).strip()
            u.add(Clip(audio_key(display), display, synth, kind, slot, from_db))

        # Pairs first, so DB-stressed words win over other copies of the same text.
        stressed_col = (
            "p.language_2_stressed" if "language_2_stressed" in pair_cols else "NULL"
        )
        vocab_join, vocab_col = (
            ("LEFT JOIN vocabulary v ON v.id = p.vocabulary_id", "v.stressed")
            if has_vocab and "vocabulary_id" in pair_cols
            else ("", "NULL")
        )
        rows = conn.execute(
            f"""SELECT e.lesson_id, p.language_2_content, {stressed_col}, {vocab_col}
                FROM pair_exercises p JOIN exercises_info e ON e.id = p.exercise_id {vocab_join}
                WHERE e.language_id = ? ORDER BY e.lesson_id, e.id, p.id""",
            (lang_id,),
        ).fetchall()
        for lesson_id, content, p_stressed, v_stressed in rows:
            synth = transfer_stress(content, p_stressed) or transfer_stress(
                content, v_stressed
            )
            add(lesson_id, "pairs", content, synth, from_db=synth is not None)

        for lesson_id, content in conn.execute(
            """SELECT e.lesson_id, t.language_2_content FROM translation_exercises t
               JOIN exercises_info e ON e.id = t.exercise_id
               WHERE e.language_id = ? ORDER BY e.lesson_id, e.id, t.id""",
            (lang_id,),
        ).fetchall():
            add(lesson_id, "translation", (content or "").strip())

        for lesson_id, sentence, answer in conn.execute(
            """SELECT e.lesson_id, f.sentence, f.correct_answer FROM fill_in_blank_exercises f
               JOIN exercises_info e ON e.id = f.exercise_id
               WHERE e.language_id = ? ORDER BY e.lesson_id, e.id, f.id""",
            (lang_id,),
        ).fetchall():
            add(
                lesson_id,
                "fill_in_blank",
                fill_blank_sentence(sentence or "", answer or ""),
            )

        convo: Dict[int, List[Tuple[str, str, str]]] = {}
        for ex_id, lesson_id, speaker, message in conn.execute(
            """SELECT e.id, e.lesson_id, c.speaker, c.message FROM conversation_exercises c
               JOIN exercises_info e ON e.id = c.exercise_id
               WHERE e.language_id = ? ORDER BY e.lesson_id, e.id, c.conversation_order, c.id""",
            (lang_id,),
        ).fetchall():
            convo.setdefault(ex_id, []).append((lesson_id, speaker, message))
        for turns in convo.values():
            slots = speaker_slots([t[1] for t in turns])
            for lesson_id, speaker, message in turns:
                add(lesson_id, "conversation", message, slot=slots[speaker])

        if skipped:
            log.warning("%s: %d rows without a lesson_id skipped", code, skipped)
        result[code] = [units[k] for k in sorted(units)]
    return result


# --------------------------------------------------------------------------
# Audio processing
# --------------------------------------------------------------------------


@dataclass
class AudioFormat:
    codec: str = "libopus"
    bitrate: str = "24k"
    container: str = "webm"
    mime: str = "audio/webm"
    pad_ms: int = 60
    trim_db: float = (
        40.0  # frames quieter than (loudest frame - trim_db) count as silence
    )
    frame_ms: int = 10

    @property
    def format_id(self) -> str:
        return f"{self.codec}-{self.bitrate}-{self.container}-pad{self.pad_ms}-trim{self.trim_db:g}-f{FORMAT_VERSION}"

    @classmethod
    def from_config(cls, cfg: dict) -> "AudioFormat":
        known = {k: v for k, v in (cfg or {}).items() if k in cls.__dataclass_fields__}
        return cls(**known)


def trim_and_pad(samples, sr: int, fmt: AudioFormat):
    """Drop leading/trailing silence (keeping one frame of margin), then pad
    ``fmt.pad_ms`` of digital silence at both ends. ``samples``: float32 numpy."""
    import numpy as np

    x = np.asarray(samples, dtype=np.float32).reshape(-1)
    hop = max(1, int(sr * fmt.frame_ms / 1000))
    n = len(x) // hop
    if n:
        frames = x[: n * hop].reshape(n, hop)
        rms = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1)) + 1e-12
        db = 20 * np.log10(rms)
        loud = np.nonzero(db > db.max() - fmt.trim_db)[0]
        if len(loud):
            start = max(0, (loud[0] - 1) * hop)
            end = min(len(x), (loud[-1] + 2) * hop)
            x = x[start:end]
    pad = np.zeros(int(sr * fmt.pad_ms / 1000), dtype=np.float32)
    return np.concatenate([pad, x, pad])


def encode(samples, sr: int, fmt: AudioFormat) -> bytes:
    """float32 PCM -> encoded clip bytes via ffmpeg (deterministic output)."""
    import numpy as np

    pcm = (
        (np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0) * 32767)
        .astype("<i2")
        .tobytes()
    )
    with tempfile.TemporaryDirectory(prefix="ahlingo-audio-") as td:
        out = Path(td) / f"clip.{fmt.container}"
        cmd = [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "s16le",
            "-ar",
            str(sr),
            "-ac",
            "1",
            "-i",
            "pipe:0",
            "-c:a",
            fmt.codec,
            "-b:a",
            fmt.bitrate,
            "-ac",
            "1",
            "-map_metadata",
            "-1",
            "-fflags",
            "+bitexact",
            "-flags:a",
            "+bitexact",
            str(out),
        ]
        r = subprocess.run(cmd, input=pcm, capture_output=True)
        if r.returncode != 0:
            raise RuntimeError(
                f"ffmpeg failed: {r.stderr.decode(errors='replace').strip()}"
            )
        return out.read_bytes()


def wav_to_float(data: bytes):
    import numpy as np

    with wave.open(io.BytesIO(data)) as w:
        sr, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width != 2:
        raise ValueError(f"expected 16-bit PCM WAV, got {width * 8}-bit")
    x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    return x, sr


# --------------------------------------------------------------------------
# Voice backends
# --------------------------------------------------------------------------


class VoiceBackend:
    """Synthesises one text with one speaker. ``voice_id`` identifies the
    model for the cache; changing the model must change it."""

    voice_id: str = ""
    speakers: List[str] = []

    def speaker(self, slot: int) -> str:
        return self.speakers[slot % len(self.speakers)] if self.speakers else ""

    def prepare(
        self, texts: Sequence[str], cache: Optional["AudioCache"] = None
    ) -> List[str]:
        """Turn display/synth texts into what the model reads (e.g. add stress)."""
        return list(texts)

    def synth(self, text: str, speaker: str):  # -> (float32 samples, sample_rate)
        raise NotImplementedError


class KokoroHTTPBackend(VoiceBackend):
    """Kokoro through an OpenAI-compatible ``/v1/audio/speech`` endpoint."""

    def __init__(
        self,
        base_url: str,
        model: str,
        speakers: Sequence[str],
        api_key: str = "",
        timeout: float = 120.0,
        retries: int = 3,
        **_,
    ):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.speakers = list(speakers)
        self.api_key = api_key
        self.timeout = timeout
        self.retries = retries
        self.voice_id = f"kokoro:{model}"

    def synth(self, text: str, speaker: str):
        body = json.dumps(
            {
                "model": self.model,
                "input": text,
                "voice": speaker,
                "response_format": "wav",
            }
        ).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        err: Optional[Exception] = None
        for _ in range(self.retries):
            try:
                req = urllib.request.Request(
                    f"{self.base_url}/audio/speech", body, headers
                )
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    return wav_to_float(r.read())
            except Exception as e:  # network hiccup: retry
                err = e
        raise RuntimeError(f"Kokoro request failed for {text[:40]!r}: {err}")


class PiperBackend(VoiceBackend):
    """Piper ``phoneme_type: text`` voices (e.g. uk_UA-ukrainian_tts) run with
    onnxruntime: the model reads characters (incl. U+0301), no espeak needed."""

    def __init__(
        self,
        model_path: str,
        speakers: Sequence[str],
        threads: int = 2,
        stress: Optional[str] = None,
        stanza_dir: Optional[str] = None,
        numbers: Optional[str] = None,
        lang: str = "",
        **_,
    ):
        import onnxruntime as ort

        mdir = Path(os.path.expanduser(model_path))
        onnx = next(mdir.glob("*.onnx"), None) if mdir.is_dir() else mdir
        if onnx is None or not onnx.exists():
            raise FileNotFoundError(f"no Piper .onnx model in {mdir}")
        cfg = json.loads(Path(str(onnx) + ".json").read_text(encoding="utf-8"))
        if cfg.get("phoneme_type") != "text":
            raise ValueError(
                f"{onnx.name}: only phoneme_type 'text' voices are supported (no espeak)"
            )
        self.idmap = {k: v[0] for k, v in cfg["phoneme_id_map"].items()}
        self.sr = cfg["audio"]["sample_rate"]
        inf = cfg.get("inference", {})
        self.scales = [
            inf.get("noise_scale", 0.667),
            inf.get("length_scale", 1.0),
            inf.get("noise_w", 0.8),
        ]
        self.speaker_ids = cfg.get("speaker_id_map") or {}
        self.speakers = list(speakers)
        for s in self.speakers:
            if self.speaker_ids and s not in self.speaker_ids:
                raise ValueError(f"speaker {s!r} not in {sorted(self.speaker_ids)}")
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        self.session = ort.InferenceSession(
            str(onnx), opts, providers=["CPUExecutionProvider"]
        )
        self.voice_id = f"piper:{onnx.stem}"
        self.stress = stress
        self.stanza_dir = stanza_dir
        self.numbers = numbers
        self.lang = lang
        self._stressifier = None

    # -- text preparation ------------------------------------------------
    def _spell_numbers(self, text: str) -> str:
        if self.numbers != "num2words":
            return text
        from num2words import num2words

        return re.sub(r"\d+", lambda m: num2words(int(m.group()), lang=self.lang), text)

    def _stressify(self, texts: List[str], cache: Optional["AudioCache"]) -> List[str]:
        if self.stress != "ukrainian-word-stress":
            return texts
        out = list(texts)
        todo = []
        for i, t in enumerate(texts):
            if STRESS_MARK in t:
                continue
            hit = cache.get_stress(self.stress, t) if cache else None
            if hit is not None:
                out[i] = hit
            else:
                todo.append(i)
        if todo:
            if self._stressifier is None:
                if self.stanza_dir:
                    os.environ["STANZA_RESOURCES_DIR"] = os.path.expanduser(
                        self.stanza_dir
                    )
                from ukrainian_word_stress import Stressifier, StressSymbol

                self._stressifier = Stressifier(
                    stress_symbol=StressSymbol.CombiningAcuteAccent
                )
            for i in todo:
                out[i] = unicodedata.normalize("NFC", self._stressifier(texts[i]))
                if cache:
                    cache.put_stress(self.stress, texts[i], out[i])
        return out

    def prepare(self, texts, cache=None):
        return self._stressify([self._spell_numbers(t) for t in texts], cache)

    # -- synthesis -------------------------------------------------------
    def ids(self, text: str) -> List[int]:
        t = text.lower().replace("’", "'").replace("ʼ", "'").replace("–", "—")
        t = unicodedata.normalize("NFD", t)
        return (
            [1, 0]
            + [x for ch in t if ch in self.idmap for x in (self.idmap[ch], 0)]
            + [2]
        )

    def synth(self, text: str, speaker: str):
        import numpy as np

        seq = np.array([self.ids(text)], dtype=np.int64)
        feeds = {
            "input": seq,
            "input_lengths": np.array([seq.shape[1]], dtype=np.int64),
            "scales": np.array(self.scales, dtype=np.float32),
        }
        if self.speaker_ids:
            feeds["sid"] = np.array([self.speaker_ids.get(speaker, 0)], dtype=np.int64)
        audio = self.session.run(None, feeds)[0].squeeze()
        return audio.astype(np.float32), self.sr


ENGINES = {"kokoro_http": KokoroHTTPBackend, "piper": PiperBackend}


def make_backend(lang: str, cfg: dict) -> VoiceBackend:
    engine = cfg.get("engine")
    if engine not in ENGINES:
        raise ValueError(
            f"{lang}: unknown audio engine {engine!r} (known: {sorted(ENGINES)})"
        )
    return ENGINES[engine](lang=lang, **{k: v for k, v in cfg.items() if k != "engine"})


# --------------------------------------------------------------------------
# Cache
# --------------------------------------------------------------------------


class AudioCache:
    """Encoded clips keyed by (voice, speaker, format, synthesis text), plus
    stress-tagger output, in ``<dir>/cache.sqlite``. Thread-safe."""

    def __init__(self, cache_dir: Path | str = DEFAULT_CACHE_DIR):
        d = Path(os.path.expanduser(str(cache_dir)))
        d.mkdir(parents=True, exist_ok=True)
        self.path = d / "cache.sqlite"
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(
            """CREATE TABLE IF NOT EXISTS clips(
                   ck TEXT PRIMARY KEY, voice TEXT, speaker TEXT, format TEXT,
                   synth_text TEXT, dur_ms INTEGER NOT NULL, data BLOB NOT NULL);
               CREATE TABLE IF NOT EXISTS stress(
                   tool TEXT, text TEXT, stressed TEXT NOT NULL, PRIMARY KEY (tool, text));"""
        )

    @staticmethod
    def clip_key(voice_id: str, speaker: str, format_id: str, synth_text: str) -> str:
        return hashlib.sha256(
            "\x1f".join((voice_id, speaker, format_id, synth_text)).encode("utf-8")
        ).hexdigest()

    def get(self, ck: str) -> Optional[Tuple[bytes, int]]:
        with self._lock:
            r = self.conn.execute(
                "SELECT data, dur_ms FROM clips WHERE ck=?", (ck,)
            ).fetchone()
        return (r[0], r[1]) if r else None

    def put(
        self, ck, voice, speaker, fmt, synth_text, data: bytes, dur_ms: int
    ) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO clips VALUES (?,?,?,?,?,?,?)",
                (ck, voice, speaker, fmt, synth_text, dur_ms, data),
            )
            self.conn.commit()

    def get_stress(self, tool: str, text: str) -> Optional[str]:
        with self._lock:
            r = self.conn.execute(
                "SELECT stressed FROM stress WHERE tool=? AND text=?", (tool, text)
            ).fetchone()
        return r[0] if r else None

    def put_stress(self, tool: str, text: str, stressed: str) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO stress VALUES (?,?,?)", (tool, text, stressed)
            )
            self.conn.commit()

    def close(self) -> None:
        self.conn.close()


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------

Produce = Callable[
    [str, str], Tuple[bytes, int]
]  # (synth_text, speaker) -> (data, dur_ms)


def backend_producer(backend: VoiceBackend, fmt: AudioFormat) -> Produce:
    def produce(text: str, speaker: str) -> Tuple[bytes, int]:
        samples, sr = backend.synth(text, speaker)
        clip = trim_and_pad(samples, sr, fmt)
        return encode(clip, sr, fmt), int(round(len(clip) * 1000 / sr))

    return produce


@dataclass
class RenderStats:
    clips: int = 0
    cached: int = 0
    synthesised: int = 0
    synth_chars: int = 0
    failed: List[str] = field(default_factory=list)


def render_units(
    units: Sequence[Unit],
    backend: VoiceBackend,
    produce: Produce,
    format_id: str,
    cache: Optional[AudioCache],
    workers: int = 4,
    progress: Optional[Callable[[int, int], None]] = None,
) -> Tuple[Dict[Tuple[str, str], Tuple[bytes, int]], RenderStats]:
    """Render every clip of ``units``. Returns {(unit_id, key): (data, dur_ms)}."""
    stats = RenderStats()
    clips = [(u.unit_id, c) for u in units for c in u.clips]
    stats.clips = len(clips)
    prepared = backend.prepare([c.synth_text for _, c in clips], cache)

    # One job per distinct (speaker, synth text); several clips may share it.
    jobs: Dict[str, Tuple[str, str]] = {}
    targets: Dict[str, List[Tuple[str, str]]] = {}
    for (uid, c), synth in zip(clips, prepared):
        spk = backend.speaker(c.speaker_slot)
        ck = AudioCache.clip_key(backend.voice_id, spk, format_id, synth)
        jobs.setdefault(ck, (synth, spk))
        targets.setdefault(ck, []).append((uid, c.key))

    out: Dict[Tuple[str, str], Tuple[bytes, int]] = {}
    todo = []
    for ck, (synth, spk) in jobs.items():
        hit = cache.get(ck) if cache else None
        if hit:
            stats.cached += 1
            for t in targets[ck]:
                out[t] = hit
        else:
            todo.append(ck)

    done = 0
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futs = {pool.submit(produce, *jobs[ck]): ck for ck in todo}
        for f in as_completed(futs):
            ck = futs[f]
            synth, spk = jobs[ck]
            done += 1
            try:
                data, dur = f.result()
            except Exception as e:
                log.error("synthesis failed (%s): %s", synth[:60], e)
                stats.failed.append(synth)
                continue
            stats.synthesised += 1
            stats.synth_chars += len(synth)
            if cache:
                cache.put(ck, backend.voice_id, spk, format_id, synth, data, dur)
            for t in targets[ck]:
                out[t] = (data, dur)
            if progress:
                progress(done, len(todo))
    return out, stats


# --------------------------------------------------------------------------
# Packs
# --------------------------------------------------------------------------


@dataclass
class PackInfo:
    id: str
    file: str
    path: Path
    sha256: str
    size: int
    items: int


def write_pack(
    out_dir: Path,
    lang: str,
    unit_id: str,
    voice: str,
    mime: str,
    rows: Iterable[Tuple[str, str, int, bytes]],
) -> PackInfo:
    """Write one unit pack; rows are (key, text, dur_ms, data). Replaces any
    older pack of the same unit in ``out_dir``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = sorted(rows, key=lambda r: r[0])
    fd, tmp_name = tempfile.mkstemp(prefix=f".{unit_id}-", suffix=".tmp", dir=out_dir)
    os.close(fd)
    tmp = Path(tmp_name)
    tmp.unlink()
    conn = sqlite3.connect(tmp)
    try:
        conn.executescript(
            """CREATE TABLE audio(key TEXT PRIMARY KEY, text TEXT NOT NULL,
                                  dur_ms INTEGER NOT NULL, data BLOB NOT NULL);
               CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);"""
        )
        conn.executemany("INSERT INTO audio VALUES (?,?,?,?)", rows)
        conn.executemany(
            "INSERT INTO meta VALUES (?,?)",
            [
                ("lang", lang),
                ("unit", unit_id),
                ("voice", voice),
                ("mime", mime),
                ("format_version", FORMAT_VERSION),
            ],
        )
        conn.commit()
        conn.execute("VACUUM")
    finally:
        conn.close()
    data = tmp.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    name = f"{unit_id}-{digest[:12]}.sqlite"
    final = out_dir / name
    os.replace(tmp, final)
    for old in out_dir.glob(f"{unit_id}-*.sqlite"):
        m = _PACK_NAME.match(old.name)
        if old.name != name and m and m.group("unit") == unit_id:
            old.unlink()
    return PackInfo(unit_id, name, final, digest, len(data), len(rows))


def read_pack(path: Path) -> PackInfo:
    data = path.read_bytes()
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        meta = dict(conn.execute("SELECT k, v FROM meta"))
        items = conn.execute("SELECT COUNT(*) FROM audio").fetchone()[0]
    finally:
        conn.close()
    return PackInfo(
        meta["unit"],
        path.name,
        path,
        hashlib.sha256(data).hexdigest(),
        len(data),
        items,
    )


def list_packs(lang_dir: Path) -> List[Path]:
    return sorted(p for p in lang_dir.glob("*.sqlite") if _PACK_NAME.match(p.name))


def pack_meta(path: Path) -> Dict[str, str]:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return dict(conn.execute("SELECT k, v FROM meta"))
    finally:
        conn.close()


def audio_manifest(audio_dir: Path, repo: str) -> Dict[str, dict]:
    """The ``audio`` section of content-manifest.json for the packs in
    ``audio_dir/<code>/``."""
    section: Dict[str, dict] = {}
    for lang_dir in sorted(p for p in Path(audio_dir).iterdir() if p.is_dir()):
        packs = list_packs(lang_dir)
        if not packs:
            continue
        code = lang_dir.name
        infos = [read_pack(p) for p in packs]
        meta = pack_meta(packs[0])
        section[code] = {
            "voice": meta.get("voice", ""),
            "mime": meta.get("mime", "audio/webm"),
            "total_size": sum(i.size for i in infos),
            "packs": [
                {
                    "id": i.id,
                    "file": i.file,
                    "url": f"https://github.com/{repo}/releases/download/audio-{code}/{i.file}",
                    "sha256": i.sha256,
                    "size": i.size,
                    "items": i.items,
                }
                for i in sorted(infos, key=lambda i: i.id)
            ],
        }
    return section


def verify_packs(units: Sequence[Unit], lang_dir: Path) -> Dict[str, List[str]]:
    """Texts the app would speak that have no clip: {unit_id: [text, ...]}."""
    by_unit: Dict[str, Path] = {}
    for p in list_packs(lang_dir):
        by_unit[_PACK_NAME.match(p.name).group("unit")] = p
    missing: Dict[str, List[str]] = {}
    for u in units:
        p = by_unit.get(u.unit_id)
        keys = set()
        if p:
            conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
            keys = {
                r[0]
                for r in conn.execute("SELECT key FROM audio WHERE length(data) > 0")
            }
            conn.close()
        lost = [c.text for c in u.clips if c.key not in keys]
        if lost:
            missing[u.unit_id] = lost
    return missing
