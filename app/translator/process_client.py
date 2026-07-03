from __future__ import annotations

import atexit
import json
import os
import subprocess
import sys
from pathlib import Path
from threading import RLock

from app.core.config import config
from app.utils.exceptions import AppError


class TranslationProcessClient:
    """Persistent JSON-lines client for the isolated Torch translation worker."""

    def __init__(self) -> None:
        self._process: subprocess.Popen[str] | None = None
        self._lock = RLock()
        atexit.register(self.close)

    def start(self) -> None:
        with self._lock:
            self._ensure_process()

    def preload(self) -> None:
        self._request({"command": "preload"})

    def is_ready(self) -> bool:
        process = self._process
        return process is not None and process.poll() is None

    def translate_suggestions(
        self,
        text: str,
        source_lang: str | None,
        target_lang: str,
        max_suggestions: int = 3,
    ) -> list[str]:
        response = self._request(
            {
                "command": "translate",
                "text": text,
                "source_lang": source_lang,
                "target_lang": target_lang,
                "max_suggestions": max_suggestions,
            }
        )
        suggestions = response.get("suggestions")
        if not isinstance(suggestions, list) or not all(
            isinstance(suggestion, str) for suggestion in suggestions
        ):
            raise AppError("Translation worker returned an invalid response.")
        return suggestions

    def close(self) -> None:
        process = self._process
        self._process = None
        if process is None or process.poll() is not None:
            return

        try:
            if process.stdin is not None:
                process.stdin.write('{"command":"shutdown"}\n')
                process.stdin.flush()
            process.wait(timeout=1)
        except (BrokenPipeError, OSError, subprocess.TimeoutExpired):
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()

    def _request(self, payload: dict) -> dict:
        with self._lock:
            process = self._ensure_process()
            assert process.stdin is not None
            assert process.stdout is not None

            try:
                process.stdin.write(json.dumps(payload, ensure_ascii=True) + "\n")
                process.stdin.flush()
                raw_response = process.stdout.readline()
            except (BrokenPipeError, OSError) as exc:
                self._process = None
                raise AppError("Translation worker stopped unexpectedly.") from exc

            if not raw_response:
                return_code = process.poll()
                self._process = None
                raise AppError(
                    f"Translation worker exited unexpectedly (code {return_code})."
                )

            try:
                response = json.loads(raw_response)
            except json.JSONDecodeError as exc:
                raise AppError("Translation worker returned malformed data.") from exc

            if not response.get("ok"):
                raise AppError(response.get("error") or "Translation failed.")
            return response

    def _ensure_process(self) -> subprocess.Popen[str]:
        if self._process is not None and self._process.poll() is None:
            return self._process

        environment = os.environ.copy()
        environment.update(
            {
                "HF_HUB_OFFLINE": "1",
                "PYTHONIOENCODING": "utf-8",
                "TRANSFORMERS_OFFLINE": "1",
            }
        )
        creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform.startswith("win") else 0
        self._process = subprocess.Popen(
            self._worker_command(),
            cwd=config.project_root,
            env=environment,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            bufsize=1,
            creationflags=creation_flags,
        )
        return self._process

    @staticmethod
    def _worker_command() -> list[str]:
        if getattr(sys, "frozen", False):
            return [sys.executable, "--translation-worker"]

        executable = Path(sys.executable)
        if executable.name.lower() == "pythonw.exe":
            console_python = executable.with_name("python.exe")
            if console_python.exists():
                executable = console_python
        return [str(executable), "-m", "app.translator.worker"]
