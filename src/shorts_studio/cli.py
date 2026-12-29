"""The `shorts-studio` command."""

import argparse
from collections.abc import Sequence

from shorts_studio import __version__
from shorts_studio.demo import run_demo


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shorts-studio",
        description="Manages 3D YouTube Shorts from idea to publication.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", title="commands")
    commands.add_parser("demo", help="send a pretend video through every step, with fake tools")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    options = parser.parse_args(argv)
    if options.command == "demo":
        run_demo()
    else:
        parser.print_help()
    return 0
