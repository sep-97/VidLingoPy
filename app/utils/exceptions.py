class AppError(Exception):
    """Base class for application-specific failures."""


class ModelNotAvailableError(AppError):
    """Raised when the local model files are missing or invalid."""


class UnsupportedLanguageError(AppError):
    """Raised when the user requests a language outside the supported set."""


class EmptyTextError(AppError):
    """Raised when the input text is empty after normalization."""


class TranslationTimeoutError(AppError):
    """Raised when translation exceeds the configured timeout."""
