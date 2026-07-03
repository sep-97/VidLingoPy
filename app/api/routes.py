from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException

from app.api.schemas import HealthResponse, TranslationRequest, TranslationResponse
from app.core.config import config
from app.core.logging import get_logger
from app.translator.service import translator
from app.utils.exceptions import (
    AppError,
    EmptyTextError,
    ModelNotAvailableError,
    TranslationTimeoutError,
    UnsupportedLanguageError,
)

logger = get_logger(__name__)
router = APIRouter()


@router.get("/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    return HealthResponse(
        status="ok",
        model_loaded=translator.is_ready(),
        model_path=str(config.model_dir),
    )


@router.post("/translate", response_model=TranslationResponse)
async def translate_text(payload: TranslationRequest) -> TranslationResponse:
    try:
        translation = await asyncio.wait_for(
            asyncio.to_thread(
                translator.translate,
                payload.text,
                payload.source_lang,
                payload.target_lang,
            ),
            timeout=config.request_timeout_seconds,
        )
    except asyncio.TimeoutError as exc:
        logger.exception("Translation request timed out.")
        raise HTTPException(status_code=504, detail="Translation request timed out.") from exc
    except (UnsupportedLanguageError, EmptyTextError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ModelNotAvailableError as exc:
        logger.exception("Model is not available for translation.")
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except AppError as exc:
        logger.exception("Application error while translating.")
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Unexpected translation error.")
        raise HTTPException(status_code=500, detail="Unexpected translation failure.") from exc

    return TranslationResponse(translation=translation)
