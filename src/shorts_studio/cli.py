"""The `shorts-studio` command."""

import argparse
from collections.abc import Sequence

from shorts_studio import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shorts-studio",
        description="Manages 3D YouTube Shorts from idea to publication.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    parser.parse_args(argv)
    # No commands exist yet, so show the help.
    parser.print_help()
    return 0
