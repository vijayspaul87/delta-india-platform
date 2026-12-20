"""Hindi and Kannada to the English words Jarvis's free readers understand.

The browser writes what it hears in the language the owner picked: Kannada in Kannada script
("ಬಿಟ್‌ಕಾಯಿನ್ ಹದಿನೈದು ನಿಮಿಷದ ಚಾರ್ಟ್ ತೆರೆ"), Hindi in Devanagari. The quick answers (quick.py)
and the screen-command hint (screen.py) read English, so each Hindi / Kannada word is turned
into its English word first ("btc 15 minute chart open"); words not in the list stay as they
are. The list is indic_words.json (the web app keeps the same file: web/src/indicWords.json).
Kannada joins endings to words (ಚಾರ್ಟನ್ನು = chart + "the"), so a word matches by its start
(also without a final virama, which an ending drops).
"""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path

INDIC = re.compile(r"[\u0900-\u097F\u0C80-\u0CFF]")
VIRAMA = ("\u0ccd", "\u094d")
DIGITS = str.maketrans("०१२३४५६७८९೦೧೨೩೪೫೬೭೮೯", "01234567890123456789")


def norm(s: str) -> str:
    """Lower case; drop joiners and the nukta; one spelling of the nasal mark."""
    return (
        s.lower()
        .replace("\u200c", "")
        .replace("\u200d", "")
        .replace("\u093c", "")
        .replace("\u0901", "\u0902")
        .translate(DIGITS)
    )


@cache
def _words() -> tuple[dict[str, str], dict[str, str]]:
    raw = json.loads((Path(__file__).parent / "indic_words.json").read_text("utf-8"))["words"]
    exact = {k.lstrip("="): v for k, v in raw.items() if k.startswith("=") or k.isascii()}
    stems = {k: v for k, v in raw.items() if not k.startswith("=") and not k.isascii()}
    # an ending drops the final virama: ಚಾರ್ಟ್ + ಅನ್ನು = ಚಾರ್ಟನ್ನು
    for k, v in list(stems.items()):
        if k[-1] in VIRAMA and len(k) > 3:
            stems.setdefault(k[:-1], v)
    return exact, stems


def word(w: str) -> str:
    exact, stems = _words()
    if w in exact:
        return exact[w]
    if not INDIC.search(w):
        return w
    best = max((k for k in stems if w.startswith(k)), key=len, default=None)
    return stems[best] if best else w


def to_english(text: str) -> str:
    """The sentence with each Hindi / Kannada word in English (unknown words kept)."""
    t = norm(text)
    if not INDIC.search(t) and not any(w in _words()[0] for w in t.split()):
        return t
    parts = re.split(r"(\s+|[?!.,।:;\"“”]+)", t)
    return "".join(word(p) if p and not p.isspace() else p for p in parts)


def is_indic(text: str) -> bool:
    return bool(INDIC.search(text))


KANNADA = re.compile(r"[\u0C80-\u0CFF]")
DEVANAGARI = re.compile(r"[\u0900-\u097F]")
TOKEN = re.compile(r"[^\s?!.,।:;\"“”()]+")


@cache
def _reply_words() -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
    r = json.loads((Path(__file__).parent / "indic_words.json").read_text("utf-8"))["reply"]
    return frozenset(r["hi"]), frozenset(r["kn"]), frozenset(r["neutral"])


def reply_lang(text: str) -> str:
    """The language to answer in: the one most of the question's words are in ("en", "hi" or
    "kn"). Words in Kannada or Devanagari script count for their language, Hindi and Kannada
    words spelled in English letters ("btc bele eshtu", "sona kaisa hai") for theirs, symbols,
    numbers and trading words for none; a tie goes to English. The microphone's language only
    tells the browser what to listen for: an English question gets an English answer.
    (The web app's langOfText in web/src/indic.ts is the same rule.)"""
    hi_w, kn_w, neutral = _reply_words()
    n = {"en": 0, "hi": 0, "kn": 0}
    for t in TOKEN.findall(norm(text)):
        if KANNADA.search(t):
            n["kn"] += 1
        elif DEVANAGARI.search(t):
            n["hi"] += 1
        elif t in neutral or not any(ch.isalpha() for ch in t):
            continue
        elif t in kn_w:
            n["kn"] += 1
        elif t in hi_w:
            n["hi"] += 1
        else:
            n["en"] += 1
    best = "kn" if n["kn"] >= n["hi"] else "hi"
    return best if n[best] > n["en"] else "en"
