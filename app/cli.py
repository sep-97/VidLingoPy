from __future__ import annotations

from app.core.logging import configure_logging, get_logger
from app.translator.languages import LANGUAGE_NAMES, SUPPORTED_LANGUAGE_CODES
from app.translator.service import translator
from app.utils.exceptions import AppError

logger = get_logger(__name__)
EXIT_COMMANDS = {"exit", "quit"}


def _prompt_language(prompt: str, allow_auto: bool) -> str:
    while True:
        raw_value = input(prompt).strip().lower()
        if raw_value in EXIT_COMMANDS:
            raise KeyboardInterrupt

        if not raw_value and allow_auto:
            return "auto"

        if raw_value in SUPPORTED_LANGUAGE_CODES:
            return raw_value

        if allow_auto and raw_value == "auto":
            return "auto"

        print(f"Supported values: {', '.join(SUPPORTED_LANGUAGE_CODES)}{' or auto' if allow_auto else ''}")


def _prompt_multiline_text() -> str:
    print("Enter text. Submit an empty line to translate.")
    lines: list[str] = []

    while True:
        line = input()
        if line.strip().lower() in EXIT_COMMANDS:
            raise KeyboardInterrupt

        if line == "":
            if lines:
                return "\n".join(lines)
            print("Text cannot be empty.")
            continue

        lines.append(line)


def run_cli() -> None:
    configure_logging()
    print("Offline NLLB Translator CLI")
    print("Supported languages:")
    for language_code in SUPPORTED_LANGUAGE_CODES:
        print(f"  {language_code}: {LANGUAGE_NAMES[language_code]}")
    print("Type exit or quit at any prompt to stop.")

    while True:
        try:
            source_lang = _prompt_language("Source language [auto/fa/en/ar/tr/ru/fr/de]: ", allow_auto=True)
            target_lang = _prompt_language("Target language [fa/en/ar/tr/ru/fr/de]: ", allow_auto=False)
            text = _prompt_multiline_text()
            translation = translator.translate(text=text, source_lang=source_lang, target_lang=target_lang)
            print("\nTranslation:")
            print(translation)
            print()
        except KeyboardInterrupt:
            print("Exiting CLI.")
            break
        except AppError as exc:
            logger.exception("Translation failed in CLI.")
            print(f"Error: {exc}\n")
        except Exception as exc:
            logger.exception("Unexpected CLI failure.")
            print(f"Unexpected error: {exc}\n")
