"""The `shorts-studio` command."""

import argparse
from collections.abc import Sequence

from shorts_studio import __version__
from shorts_studio.dashboard.run import PORT, run_dashboard
from shorts_studio.demo import run_demo


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shorts-studio",
        description="Manages 3D YouTube Shorts from idea to publication.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", title="commands")
    commands.add_parser("demo", help="send a pretend video through every step, with fake tools")
    dashboard = commands.add_parser("dashboard", help="open the dashboard in your browser")
    dashboard.add_argument("--demo", action="store_true", help="use fake tools and pretend videos")
    dashboard.add_argument("--port", type=int, default=PORT, help=f"default: {PORT}")
    dashboard.add_argument("--no-browser", action="store_true", help="do not open the browser")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    options = parser.parse_args(argv)
    if options.command == "demo":
        run_demo()
    elif options.command == "dashboard":
        return run_dashboard(options.demo, options.port, not options.no_browser)
    else:
        parser.print_help()
    return 0
