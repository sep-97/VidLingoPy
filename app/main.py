from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes import router
from app.core.logging import configure_logging, get_logger
from app.translator.service import translator

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    configure_logging()
    logger.info("Starting API and preloading local model.")
    await asyncio.to_thread(translator.preload)
    logger.info("API startup completed.")
    yield


def create_app() -> FastAPI:
    application = FastAPI(
        title="Offline NLLB Translator",
        version="1.0.0",
        lifespan=lifespan,
    )
    application.include_router(router)
    return application


app = create_app()
