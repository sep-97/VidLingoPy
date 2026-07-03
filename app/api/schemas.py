from __future__ import annotations

from pydantic import BaseModel, Field


class TranslationRequest(BaseModel):
    text: str = Field(..., min_length=1, description="Text to translate")
    source_lang: str = Field(default="auto", description="Source language code or auto")
    target_lang: str = Field(..., min_length=2, description="Target language code")


class TranslationResponse(BaseModel):
    translation: str


class HealthResponse(BaseModel):
    status: str
    model_loaded: bool
    model_path: str
