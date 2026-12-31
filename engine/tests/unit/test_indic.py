"""Hindi and Kannada words read as English by the free readers (engine/jarvis/indic.py)."""

from pathlib import Path

from engine.jarvis import quick, screen
from engine.jarvis.indic import reply_lang, to_english

ROOT = Path(__file__).resolve().parents[3]


def test_the_web_app_has_the_same_word_list():
    a = (ROOT / "engine/jarvis/indic_words.json").read_text("utf-8")
    assert a == (ROOT / "web/src/indicWords.json").read_text("utf-8")


def test_words_stems_endings_digits():
    assert to_english("ಬಿಟ್‌ಕಾಯಿನ್ ಹದಿನೈದು ನಿಮಿಷದ ಚಾರ್ಟ್ ತೆರೆ") == "btc 15 minute chart open"
    assert to_english("ಚಿನ್ನದ ಚಾರ್ಟನ್ನು ಫುಲ್ ಸ್ಕ್ರೀನ್ ತೋರಿಸು") == "gold chart full screen show"
    assert to_english("बिटकॉइन का पंद्रह मिनट का चार्ट खोलो") == "btc ka 15 minute ka chart open"
    assert to_english("ಬಿಟ್ ಕಾಯಿನ್ ೧೫") == "bit coin 15"
    assert to_english("एकदम ठीक") == "एकदम ok"  # एक (one) only as a whole word
    assert to_english("open the gold chart") == "open the gold chart"


def test_quick_answers_in_hindi_and_kannada():
    cases = {
        "ಬಿಟ್‌ಕಾಯಿನ್ ಬೆಲೆ ಎಷ್ಟು": ("price", "BTCUSD"),
        "सोने की कीमत क्या है": ("price", "XAUTUSD"),
        "ನನ್ನ ಪೊಸಿಷನ್ ಏನು": ("positions", None),
        "ಇವತ್ತು ಲಾಭ ಎಷ್ಟು": ("pnl", None),
        "ಸಮಯ ಎಷ್ಟು": ("time", None),
        "टाइम क्या है": ("time", None),
        "ಯಾಕೆ ಇವತ್ತು ಟ್ರೇಡ್ ಇಲ್ಲ": ("why_no_trades", None),
        "ಇವತ್ತಿನ ನ್ಯೂಸ್": ("news", None),
        "मेरे ऑर्डर": ("orders", None),
        "ಕಿಲ್ ಸ್ವಿಚ್ ಸ್ಥಿತಿ": ("kill", None),
        "ನಮಸ್ಕಾರ": ("awake", None),
        "ಚಿನ್ನದ ಟ್ರೆಂಡ್ ಏನು": ("trend", "XAUTUSD"),
        "चार्ट पर क्या हो रहा है": ("story", None),
        "बिटकॉइन में क्या चल रहा है": ("story", "BTCUSD"),
        "ಚಾರ್ಟ್ ನಲ್ಲಿ ಏನಾಗುತ್ತಿದೆ": ("story", None),
        "ಚಿನ್ನದಲ್ಲಿ ಏನು ನಡೆಯುತ್ತಿದೆ": ("story", "XAUTUSD"),
    }
    for text, (kind, sym) in cases.items():
        q = quick.match(text)
        assert q is not None and (q.kind, q.symbol) == (kind, sym), (text, q)
    # a view or a trade question goes to the AI (which answers in that language)
    for text in ("ಚಿನ್ನ ಖರೀದಿಸಬೇಕಾ", "ಬಿಟ್‌ಕಾಯಿನ್ ಏಕೆ ಬೀಳುತ್ತಿದೆ", "सोना खरीदूँ क्या"):
        assert quick.match(text) is None, text
    # fixed answers exist in all three languages
    for key, said in quick.SAID.items():
        assert set(said) == {"en", "hi", "kn"}, key


def test_screen_hint_reads_kannada():
    assert screen.looks_like_screen(to_english("ಚಿನ್ನದ ಚಾರ್ಟ್ ಹದಿನೈದು ನಿಮಿಷ"))


# question -> the language Jarvis answers in (the web app's langOfText has the same cases)
REPLY_CASES = [
    ("what is the btc price", "en"),
    ("BTC 15m chart", "en"),
    ("how is gold doing today?", "en"),
    ("btc price kya hai", "hi"),
    ("sona kaisa hai?", "hi"),
    ("btc bele eshtu", "kn"),
    ("gold bele hege ide", "kn"),
    ("ಬಿಟ್‌ಕಾಯಿನ್ ಬೆಲೆ ಎಷ್ಟು", "kn"),
    ("बिटकॉइन की कीमत", "hi"),
    ("show me the gold chart torisu", "en"),  # most words English
    ("btc chart torisu", "kn"),  # trading words count for nothing
    ("ok", "en"),
    ("", "en"),
]


def test_answer_in_the_language_of_the_question():
    for text, want in REPLY_CASES:
        assert reply_lang(text) == want, text


def test_screen_reader_knows_the_smc_layer():
    fields = {"kind": "chart", "symbol": "XAUTUSD", "res": "15m", "full": False, "draw": False,
              "trend": "unchanged", "zones": "unchanged", "va": "unchanged", "ob": "unchanged",
              "smc": "on", "strong": "off", "patterns": "on", "box": "off",
              "page": "none"}  # fmt: skip
    assert screen.command(fields)["overlays"] == {
        "smc": True,
        "strong": False,
        "patterns": True,
        "box": False,
    }  # type: ignore[index]
    assert "smc" in screen.SCHEMA["required"]
    assert screen.looks_like_screen("put the fair value gaps on gold")
