from __future__ import annotations

from functools import lru_cache
from threading import RLock
from typing import Any

from app.core.config import config
from app.core.logging import get_logger
from app.translator.detector import detect_language
from app.translator.languages import get_nllb_code, is_supported_language, normalize_language_code
from app.utils.exceptions import EmptyTextError, ModelNotAvailableError, UnsupportedLanguageError

logger = get_logger(__name__)

torch: Any | None = None
AutoModelForSeq2SeqLM: Any | None = None
AutoTokenizer: Any | None = None


class LocalNllbTranslator:
    """Offline NLLB translator that loads strictly from a local directory."""

    _torch_configured = False

    def __init__(self) -> None:
        self._model = None
        self._tokenizer = None
        self._lock = RLock()

    def preload(self) -> None:
        self._ensure_loaded()

    def is_ready(self) -> bool:
        return self._model is not None and self._tokenizer is not None

    def translate(self, text: str, source_lang: str | None, target_lang: str) -> str:
        return self.translate_suggestions(text, source_lang, target_lang, max_suggestions=1)[0]

    def translate_suggestions(
        self,
        text: str,
        source_lang: str | None,
        target_lang: str,
        max_suggestions: int = 3,
    ) -> list[str]:
        normalized_text = " ".join(text.strip().split())
        if not normalized_text:
            raise EmptyTextError("Text must not be empty.")

        if len(normalized_text) > config.max_input_chars:
            raise ValueError(f"Text exceeds the {config.max_input_chars} character limit.")

        source_code = self._resolve_source_language(normalized_text, source_lang)
        target_code = self._resolve_target_language(target_lang)

        if source_code == target_code:
            return [normalized_text]

        safe_max_suggestions = max(1, min(max_suggestions, 5))
        return self._translate_cached(normalized_text, source_code, target_code, safe_max_suggestions)

    def _resolve_source_language(self, text: str, source_lang: str | None) -> str:
        normalized_source = normalize_language_code(source_lang)
        if normalized_source == "auto":
            detected = detect_language(text)
            logger.info("Detected source language: %s", detected)
            return detected

        if not is_supported_language(normalized_source):
            raise UnsupportedLanguageError(f"Unsupported source language: {normalized_source}")
        return normalized_source

    def _resolve_target_language(self, target_lang: str | None) -> str:
        normalized_target = normalize_language_code(target_lang)
        if normalized_target == "auto":
            raise UnsupportedLanguageError("Target language must be one of the supported language codes.")
        if not is_supported_language(normalized_target):
            raise UnsupportedLanguageError(f"Unsupported target language: {normalized_target}")
        return normalized_target

    def _ensure_loaded(self) -> None:
        if self.is_ready():
            return

        with self._lock:
            if self.is_ready():
                return

            if not config.model_dir.exists():
                raise ModelNotAvailableError(
                    f"Model directory not found: {config.model_dir}. Run scripts/download_model.py first."
                )

            torch_module, tokenizer_cls, model_cls = self._load_runtime_dependencies()
            self._configure_torch_for_cpu(torch_module)

            try:
                logger.info("Loading tokenizer from %s", config.model_dir)
                self._tokenizer = tokenizer_cls.from_pretrained(
                    config.model_dir,
                    local_files_only=True,
                    use_fast=False,
                )
                logger.info("Loading model from %s", config.model_dir)
                self._model = model_cls.from_pretrained(
                    config.model_dir,
                    local_files_only=True,
                )
            except OSError as exc:
                raise ModelNotAvailableError(
                    f"Could not load the local model from {config.model_dir}: {exc}"
                ) from exc

            self._model.to("cpu")
            self._model.eval()
            logger.info("Local NLLB model loaded successfully.")

    def _load_runtime_dependencies(self):
        global torch, AutoModelForSeq2SeqLM, AutoTokenizer

        if torch is None or AutoModelForSeq2SeqLM is None or AutoTokenizer is None:
            import torch as torch_module
            from transformers import AutoModelForSeq2SeqLM as model_cls
            from transformers import AutoTokenizer as tokenizer_cls

            torch = torch_module
            AutoModelForSeq2SeqLM = model_cls
            AutoTokenizer = tokenizer_cls

        return torch, AutoTokenizer, AutoModelForSeq2SeqLM

    @classmethod
    def _configure_torch_for_cpu(cls, torch_module) -> None:
        if cls._torch_configured:
            return

        torch_module.set_grad_enabled(False)
        torch_module.set_num_threads(config.cpu_threads)
        if hasattr(torch_module, "set_num_interop_threads"):
            try:
                torch_module.set_num_interop_threads(1)
            except RuntimeError:
                logger.debug("Interop thread count was already configured.")

        cls._torch_configured = True
        logger.info("Torch configured for CPU-only inference with %s threads.", config.cpu_threads)

    @lru_cache(maxsize=128)
    def _translate_cached(self, text: str, source_code: str, target_code: str, max_suggestions: int) -> list[str]:
        self._ensure_loaded()
        torch_module, _, _ = self._load_runtime_dependencies()
        assert self._tokenizer is not None
        assert self._model is not None

        self._tokenizer.src_lang = get_nllb_code(source_code)
        encoded_inputs = self._tokenizer(
            text,
            return_tensors="pt",
            truncation=True,
            max_length=config.max_input_tokens,
        )
        encoded_inputs = {key: value.to("cpu") for key, value in encoded_inputs.items()}

        forced_bos_token_id = self._tokenizer.convert_tokens_to_ids(get_nllb_code(target_code))
        num_beams = max(2, max_suggestions)

        with torch_module.inference_mode(), torch_module.no_grad():
            generated_tokens = self._model.generate(
                **encoded_inputs,
                forced_bos_token_id=forced_bos_token_id,
                max_new_tokens=config.max_new_tokens,
                num_beams=num_beams,
                num_return_sequences=max_suggestions,
                do_sample=False,
                early_stopping=True,
            )

        raw_translations = self._tokenizer.batch_decode(generated_tokens, skip_special_tokens=True)
        suggestions: list[str] = []
        seen = set()
        for translation in raw_translations:
            cleaned_translation = translation.strip()
            if not cleaned_translation or cleaned_translation in seen:
                continue
            seen.add(cleaned_translation)
            suggestions.append(cleaned_translation)

        if not suggestions:
            suggestions.append(text)

        logger.info(
            "Translation completed from %s to %s with %s suggestion(s)",
            source_code,
            target_code,
            len(suggestions),
        )
        return suggestions


translator = LocalNllbTranslator()