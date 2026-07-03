from __future__ import annotations

import os
import sys
from pathlib import Path

from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.config import config
from app.core.logging import configure_logging, get_logger

logger = get_logger(__name__)
REQUIRED_FILES = (
    "config.json",
    "generation_config.json",
    "special_tokens_map.json",
    "tokenizer_config.json",
)


def _model_already_downloaded(model_dir: Path) -> bool:
    return model_dir.exists() and all((model_dir / file_name).exists() for file_name in REQUIRED_FILES)


def download_model() -> None:
    configure_logging()
    os.environ["CUDA_VISIBLE_DEVICES"] = ""

    if _model_already_downloaded(config.model_dir):
        logger.info("Model already exists at %s", config.model_dir)
        return

    config.model_dir.mkdir(parents=True, exist_ok=True)
    logger.info("Downloading tokenizer %s", config.model_id)
    tokenizer = AutoTokenizer.from_pretrained(config.model_id, use_fast=False)
    logger.info("Downloading model %s", config.model_id)
    model = AutoModelForSeq2SeqLM.from_pretrained(config.model_id)

    logger.info("Saving tokenizer to %s", config.model_dir)
    tokenizer.save_pretrained(config.model_dir)
    logger.info("Saving model to %s", config.model_dir)
    model.save_pretrained(config.model_dir)
    logger.info("Model downloaded and saved locally.")


if __name__ == "__main__":
    download_model()
