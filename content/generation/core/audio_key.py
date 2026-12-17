"""Lookup key for pronunciation-audio clips.

The app computes the same key from the text it passes to ``speak()`` and looks
the clip up in the downloaded audio pack for the unit, so this function is a
contract with ``ahlingo_app``: change it only together with the app.

    norm(text): NFC -> drop every U+0301 -> collapse whitespace runs -> trim
    key(text):  sha256(norm(text).encode("utf-8")).hexdigest()[:32]
"""

import hashlib
import re
import unicodedata

STRESS_MARK = "́"
_WS = re.compile(r"\s+")


def norm(text: str) -> str:
    t = unicodedata.normalize("NFC", text).replace(STRESS_MARK, "")
    return _WS.sub(" ", t).strip()


def audio_key(text: str) -> str:
    return hashlib.sha256(norm(text).encode("utf-8")).hexdigest()[:32]
