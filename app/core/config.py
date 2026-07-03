from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AppConfig:
    project_root: Path
    model_id: str
    model_dir: Path
    cpu_threads: int
    request_timeout_seconds: int
    max_input_chars: int
    max_input_tokens: int
    max_new_tokens: int


def _default_thread_count() -> int:
    cpu_count = os.cpu_count() or 1
    return max(1, min(cpu_count, 4))


def get_config() -> AppConfig:
    project_root = Path(__file__).resolve().parents[2]
    model_dir = project_root / "models" / "nllb-200-distilled-600M"
    return AppConfig(
        project_root=project_root,
        model_id="facebook/nllb-200-distilled-600M",
        model_dir=model_dir,
        cpu_threads=_default_thread_count(),
        request_timeout_seconds=45,
        max_input_chars=4000,
        max_input_tokens=512,
        max_new_tokens=196,
    )


config = get_config()
