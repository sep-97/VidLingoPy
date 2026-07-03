from __future__ import annotations

import re
from collections import Counter

from app.translator.languages import SUPPORTED_LANGUAGE_CODES
from app.utils.exceptions import UnsupportedLanguageError

PERSIAN_MARKERS = set("پچژگکیەی")
TURKISH_MARKERS = set("çğıİöşüÇĞİÖŞÜ")
RUSSIAN_MARKERS = set("ёЁыэъЫЭЪ")

LATIN_STOPWORDS = {
    "en": {"the", "and", "you", "are", "with", "hello", "world", "this", "that"},
    "fr": {"le", "la", "les", "des", "une", "bonjour", "avec", "pour", "est"},
    "de": {"der", "die", "das", "und", "ist", "nicht", "hallo", "mit", "für"},
    "tr": {"ve", "bir", "bu", "için", "merhaba", "dünya", "çok", "şu", "ile"},
}


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[A-Za-zÀ-ÿ]+", text.lower())


def detect_language(text: str) -> str:
    stripped = text.strip()
    if not stripped:
        raise UnsupportedLanguageError(
            f"Could not detect the source language. Supported languages: {', '.join(SUPPORTED_LANGUAGE_CODES)}"
        )

    if any("\u0400" <= char <= "\u04FF" for char in stripped):
        return "ru"

    arabic_script_chars = [char for char in stripped if "\u0600" <= char <= "\u06FF"]
    if arabic_script_chars:
        if any(char in PERSIAN_MARKERS for char in arabic_script_chars):
            return "fa"
        return "ar"

    if any(char in TURKISH_MARKERS for char in stripped):
        return "tr"

    if any(char in RUSSIAN_MARKERS for char in stripped):
        return "ru"

    tokens = _tokenize(stripped)
    if not tokens:
        return "en"

    scores = Counter()
    for token in tokens:
        for language_code, stopwords in LATIN_STOPWORDS.items():
            if token in stopwords:
                scores[language_code] += 2

    joined = " ".join(tokens)
    if any(fragment in joined for fragment in ("sch", "nicht", "ein", "ich")):
        scores["de"] += 1
    if any(fragment in joined for fragment in ("que", "avec", "bonjour", "être")):
        scores["fr"] += 1
    if any(fragment in joined for fragment in ("merhaba", "ş", "ğ", "iç", "bir")):
        scores["tr"] += 1
    if any(fragment in joined for fragment in ("hello", "world", "with", "that", "this")):
        scores["en"] += 1

    if scores:
        return scores.most_common(1)[0][0]

    return "en"
