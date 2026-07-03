from __future__ import annotations

from typing import Dict

LANGUAGE_CODE_MAP: Dict[str, str] = {
    "fa": "pes_Arab",
    "en": "eng_Latn",
    "ar": "arb_Arab",
    "tr": "tur_Latn",
    "ru": "rus_Cyrl",
    "fr": "fra_Latn",
    "de": "deu_Latn",
}

LANGUAGE_NAMES: Dict[str, str] = {
    "fa": "Persian",
    "en": "English",
    "ar": "Arabic",
    "tr": "Turkish",
    "ru": "Russian",
    "fr": "French",
    "de": "German",
}

SUPPORTED_LANGUAGE_CODES = tuple(LANGUAGE_CODE_MAP.keys())


def normalize_language_code(language_code: str | None) -> str:
    normalized = (language_code or "auto").strip().lower()
    return normalized or "auto"


def is_supported_language(language_code: str) -> bool:
    return language_code in LANGUAGE_CODE_MAP


def get_nllb_code(language_code: str) -> str:
    return LANGUAGE_CODE_MAP[language_code]
