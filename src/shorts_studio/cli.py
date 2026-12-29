"""The `shorts-studio` command."""

import argparse
from collections.abc import Sequence

from shorts_studio import __version__
from shorts_studio.claude_code import ClaudeCode, ClaudeError, check
from shorts_studio.concepts import load_concepts
from shorts_studio.dashboard.run import PORT, run_dashboard
from shorts_studio.demo import run_demo
from shorts_studio.paths import CONCEPTS


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shorts-studio",
        description="Manages 3D YouTube Shorts from idea to publication.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", title="commands")
    commands.add_parser("demo", help="send a pretend video through every step, with fake tools")
    commands.add_parser("concepts", help="list the concepts and check their settings")
    claude = commands.add_parser("claude", help="sign in to Claude with your plan, or check it")
    claude.add_argument(
        "action",
        choices=("login", "check"),
        help="login opens your browser; check asks Claude one short question",
    )
    dashboard = commands.add_parser("dashboard", help="open the dashboard in your browser")
    dashboard.add_argument("--demo", action="store_true", help="use fake tools and pretend videos")
    dashboard.add_argument("--port", type=int, default=PORT, help=f"default: {PORT}")
    dashboard.add_argument("--no-browser", action="store_true", help="do not open the browser")
    return parser


def show_concepts() -> int:
    concepts, problems = load_concepts(CONCEPTS)
    for concept in concepts.values():
        print(f"{concept.name} ({concept.id})")
        print(f"  {concept.summary}")
        print(f"  {concept.shortest} to {concept.longest} seconds, ", end="")
        print(f"{concept.width} x {concept.height}, {len(concept.steps)} steps")
        print("  Ideas are scored on: ", end="")
        print(", ".join(f"{c.name} (x{c.weight})" for c in concept.scoring))
    for problem in problems:
        print(f"Problem: {problem}")
    return 1 if problems else 0


def use_claude(action: str) -> int:
    claude = ClaudeCode()
    try:
        if action == "login":
            return claude.login()
        return 0 if check(claude) else 1
    except ClaudeError as error:
        print(error)
        return 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    options = parser.parse_args(argv)
    if options.command == "demo":
        run_demo()
    elif options.command == "concepts":
        return show_concepts()
    elif options.command == "claude":
        return use_claude(options.action)
    elif options.command == "dashboard":
        return run_dashboard(options.demo, options.port, not options.no_browser)
    else:
        parser.print_help()
    return 0
