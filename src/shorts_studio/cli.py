"""The `shorts-studio` command."""

import argparse
from collections.abc import Sequence

from shorts_studio import __version__, folders, moving, publish_kit, skills, universe_tool
from shorts_studio.claude_code import ClaudeCode, ClaudeError, check
from shorts_studio.concepts import load_concepts
from shorts_studio.dashboard.run import PORT, run_dashboard
from shorts_studio.demo import run_demo
from shorts_studio.folders import FolderError, Folders
from shorts_studio.music_tools import use_music
from shorts_studio.real_steps import update_skills
from shorts_studio.settings import ConceptError
from shorts_studio.skills import SkillError
from shorts_studio.texts_tools import use_texts
from shorts_studio.ttsforfree import SERVICE
from shorts_studio.universe_tool import ToolError
from shorts_studio.voice_tools import use_voice
from shorts_studio.voices import CHOICES
from shorts_studio.worker import AlreadyRunning, only_worker


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shorts-studio",
        description="Manages 3D YouTube Shorts from idea to publication.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", title="commands")
    commands.add_parser("demo", help="send a pretend video through every step, with fake tools")
    folder = commands.add_parser(
        "folder", help="show the folder of everything the app makes, or choose another one"
    )
    folder.add_argument("path", nargs="?", help="where the files should move")
    commands.add_parser("concepts", help="list the concepts and check their settings")
    commands.add_parser("skills", help="get the latest skills, and check that the app can use them")
    claude = commands.add_parser("claude", help="sign in to Claude with your plan, or check it")
    claude.add_argument(
        "action",
        choices=("login", "check"),
        help="login opens your browser; check asks Claude one short question",
    )
    voice = commands.add_parser("voice", help="set up the official voices, or change voice")
    voice.add_argument(
        "action",
        choices=("login", "logout", "key", "check", "compare", "use", "forget-key"),
        help="login opens your browser to sign in to TTSForFree; key saves your Azure key;"
        " check says one short sentence; compare reads your newest script with every voice;"
        " use changes the voice of the next narrations",
    )
    voice.add_argument(
        "choice", nargs="?", choices=CHOICES, help="for use, and for check ttsforfree"
    )
    music = commands.add_parser(
        "music", help="install ACE-Step, the AI model that makes the music, or test it"
    )
    music.add_argument(
        "action",
        choices=("install", "check"),
        help="install downloads 13 GB, once; check makes a short piece",
    )
    texts = commands.add_parser("texts", help="install Remotion, which draws the texts, or test it")
    texts.add_argument(
        "action",
        choices=("install", "check"),
        help="install gets its exact version; check draws a short test video",
    )
    dashboard = commands.add_parser("dashboard", help="open the dashboard in your browser")
    dashboard.add_argument("--demo", action="store_true", help="use fake tools and pretend videos")
    dashboard.add_argument("--port", type=int, default=PORT, help=f"default: {PORT}")
    dashboard.add_argument("--no-browser", action="store_true", help="do not open the browser")
    return parser


def show_concepts(home: Folders) -> int:
    concepts, problems = load_concepts(home.concepts, home.universes)
    for concept in concepts.values():
        print(f"{concept.name} ({concept.id})")
        print(f"  {concept.summary}")
        print(f"  {concept.shortest} to {concept.longest} seconds, ", end="")
        print(f"{concept.width} x {concept.height}, {len(concept.steps)} steps")
        if concept.universe:
            print(f"  Universe: {concept.universe.name}, version {concept.universe.version}")
        print("  Ideas are scored on: ", end="")
        print(", ".join(f"{c.name} (x{c.weight})" for c in concept.scoring))
    for problem in problems:
        print(f"Problem: {problem}")
    return 1 if problems else 0


def get_skills(home: Folders) -> int:
    skills.use(home.data)
    try:
        with only_worker(home.data):
            if not update_skills():
                return 1
            universe_tool.check_skill()
            print("Universe skill: its script works with the app")
            publish_kit.check_skill()
            print("Studio skill: its script works with the app")
            return 0
    except (ToolError, SkillError, ConceptError) as error:
        print(f"Skills: the app cannot use them. {error}")
        return 1
    except AlreadyRunning:
        print("Close the app first. It also gets the latest skills each time it starts")
        return 1


def use_folder(path: str | None) -> int:
    if path:
        print(moving.choose(path))
        return 0
    choice = folders.read()
    print(choice.folder or "Not made yet: the app makes it at its first start")
    if choice.move_to:
        print(f"At the next start, the files move to {choice.move_to}")
    return 0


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
    try:
        return run(parser, options)
    except (FolderError, AlreadyRunning) as error:
        print(error)
        return 1


def run(parser: argparse.ArgumentParser, options: argparse.Namespace) -> int:
    if options.command == "demo":
        run_demo()
    elif options.command == "concepts":
        return show_concepts(moving.ready())
    elif options.command == "folder":
        return use_folder(options.path)
    elif options.command == "skills":
        return get_skills(moving.ready())
    elif options.command == "claude":
        return use_claude(options.action)
    elif options.command == "voice":
        checks = options.action == "check" and options.choice == SERVICE
        if options.choice and options.action != "use" and not checks:
            parser.error("write: voice use, then a voice, or: voice check ttsforfree")
        return use_voice(options.action, options.choice, data=moving.ready().data)
    elif options.command == "texts":
        return use_texts(options.action, moving.ready().data)
    elif options.command == "music":
        return use_music(options.action, moving.ready().data)
    elif options.command == "dashboard":
        return run_dashboard(options.demo, options.port, not options.no_browser)
    else:
        parser.print_help()
    return 0
