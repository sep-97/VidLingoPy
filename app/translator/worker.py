from __future__ import annotations

import json
import sys

from app.translator.service import LocalNllbTranslator


def handle_request(translator: LocalNllbTranslator, request: dict) -> dict:
    command = request.get("command")
    if command == "preload":
        translator.preload()
        return {"ok": True}
    if command != "translate":
        raise ValueError(f"Unknown worker command: {command}")

    suggestions = translator.translate_suggestions(
        text=request.get("text", ""),
        source_lang=request.get("source_lang"),
        target_lang=request.get("target_lang", ""),
        max_suggestions=request.get("max_suggestions", 3),
    )
    return {"ok": True, "suggestions": suggestions}


def run_worker() -> int:
    translator = LocalNllbTranslator()
    try:
        translator.preload()
    except Exception:
        # Report a detailed error in response to the first request instead of
        # killing the worker before the desktop client can receive it.
        pass

    for raw_request in sys.stdin:
        try:
            request = json.loads(raw_request)
            if request.get("command") == "shutdown":
                break
            response = handle_request(translator, request)
        except Exception as exc:
            response = {"ok": False, "error": str(exc)}

        sys.stdout.write(json.dumps(response, ensure_ascii=True) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(run_worker())
