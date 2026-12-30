"""Runs the script of the universe-architect skill, which checks and releases a universe.

It is the only file that starts Node.js. Claude never runs this script: the app gives it fixed
commands, in a clean environment.
"""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from shorts_studio.claude_code import ALLOWED_VARIABLES
from shorts_studio.skills import Skill
from shorts_studio.universe import PACKAGES, Universe, load_universe

SKILL = Skill("universe", "universe-architect")
SCRIPT = "scripts/universe.mjs"
EXAMPLE = "examples/plumb"
SECONDS = 60  # for one command
INSTALL = "winget install --id OpenJS.NodeJS.LTS --exact"
UNFINISHED = ": still to write: "
# Every character needs a picture for image models. Here, Blender builds them from the words.
NOT_FOR_US = "no approved reference picture"


class ToolError(Exception):
    """The script could not run, or did not do its work. The message is for the owner."""


def check_node() -> str:
    program = shutil.which("node")
    if program is None:
        raise ToolError(
            f"Node.js is not installed, and the universe skill needs it. Run in PowerShell:"
            f" {INSTALL}. Then start the app again from a new window"
        )
    return program


def check(folder: Path) -> tuple[list[str], list[str]]:
    """What must be corrected in a universe, and what is only advice."""
    code, said = _run("check", str(folder))
    problems, advice = [], []
    for line in said.splitlines():
        kind, _, text = line.partition(" ")
        text = text.strip()
        if kind == "error" or (kind == "warning" and UNFINISHED in text):
            problems.append(text)
        elif kind == "warning" and NOT_FOR_US not in text:
            advice.append(text)
    if code and not problems:
        raise ToolError(f"The universe could not be checked: {said[-500:]}")
    return problems, advice


def publish(folder: Path, summary: str) -> Universe:
    """Gives a checked universe its first version, and makes the packages that the app reads."""
    _must("release", str(folder), "--summary", summary)
    everything = ("--characters", "all", "--locations", "all", "--objects", "all")
    for work in PACKAGES:
        _must("extract", str(folder), "--for", work, *everything, "--save", f"series-{work}")
    return load_universe(folder)


def check_skill() -> None:
    """Sends the skill's own example through the same work, to see that the app can use it."""
    with tempfile.TemporaryDirectory(prefix="shorts-studio-universe-") as name:
        example = SKILL.folder / EXAMPLE
        folder = Path(name) / example.name
        made_by_the_script = shutil.ignore_patterns("contexts", "released.json", "changelog.json")
        shutil.copytree(example, folder, ignore=made_by_the_script)
        problems, _ = check(folder)
        if problems:
            raise ToolError(f"The example of the universe skill has a mistake: {problems[0]}")
        publish(folder, "A check by the app")


def _must(*arguments: str) -> None:
    code, said = _run(*arguments)
    if code:
        raise ToolError(f"The universe could not be saved: {said[-500:]}")


def _run(*arguments: str) -> tuple[int, str]:
    script = SKILL.path(SCRIPT)
    kept = {name: value for name, value in os.environ.items() if name.upper() in ALLOWED_VARIABLES}
    try:
        done = subprocess.run(  # noqa: S603 - fixed commands, without a shell
            [check_node(), str(script), *arguments],
            cwd=script.parent,
            env=kept,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=SECONDS,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ToolError(f"The universe skill's script did not work: {error}") from error
    return done.returncode, f"{done.stdout}\n{done.stderr}".strip()
