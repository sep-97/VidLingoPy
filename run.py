from __future__ import annotations

import argparse

from app.cli import run_cli
from main import launch_player


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="VidLingo offline video player and translator")
    subparsers = parser.add_subparsers(dest="command")

    player_parser = subparsers.add_parser("player", help="Run the video player")
    player_parser.set_defaults(command="player")

    cli_parser = subparsers.add_parser("cli", help="Run the interactive CLI")
    cli_parser.set_defaults(command="cli")

    api_parser = subparsers.add_parser("api", help="Run the FastAPI server")
    api_parser.add_argument("--host", default="127.0.0.1")
    api_parser.add_argument("--port", default=8000, type=int)
    api_parser.set_defaults(command="api")

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    command = args.command or "player"

    if command == "api":
        import uvicorn

        uvicorn.run("app.main:app", host=args.host, port=args.port, reload=False)
        return

    if command == "player":
        launch_player()
        return

    run_cli()


if __name__ == "__main__":
    main()
