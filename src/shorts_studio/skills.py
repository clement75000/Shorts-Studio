"""The owner's skills, from the repository that `.claude/settings.json` subscribes to.

Claude Code reads that file by itself when someone works on the project. The app's own Claude loads
no plugins, so the app downloads the same repository into the owner's folder each time it starts,
and sends the pages that a step needs. This project keeps no copy of them.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from shorts_studio.paths import ROOT

MARKETPLACE = "claude-skills"
SUBSCRIPTION = ROOT / ".claude" / "settings.json"
HOME = Path("skills-not-found")  # `use` sets the real place
SECONDS = 60  # for one Git command


class SkillError(Exception):
    """A skill cannot be downloaded or read. The message is written for the owner."""


def use(data: Path) -> None:
    """Says where the skills are: in the folder that the owner chose. Never edit them there."""
    global HOME
    HOME = data / "skills" / MARKETPLACE


@dataclass(frozen=True)
class Skill:
    plugin: str
    name: str

    @property
    def folder(self) -> Path:
        return HOME / "plugins" / self.plugin / "skills" / self.name

    def page(self, name: str) -> str:
        return self.file(f"references/{name}.md")

    def file(self, name: str) -> str:
        return self.path(name).read_text(encoding="utf-8")

    def path(self, name: str) -> Path:
        path = self.folder / name
        if not path.is_file():
            raise SkillError(
                f"The file {name} of the skill {self.name} is not on this computer. Connect to the"
                " internet, then start the app again"
            )
        return path

    def pages(self, names: Sequence[str]) -> str:
        return "\n".join(self.page(name) for name in names)


def refresh(check: Callable[[], None], address: str | None = None) -> str:
    """Gets the latest skills, and says what happened.

    `check` raises SkillError if the app cannot use them. Then the version before stays in place.
    """
    before = _git("rev-parse", "HEAD") if (HOME / ".git").is_dir() else None
    try:
        address = address or _address()
        if before is None:
            _download(address)
        else:
            _git("fetch", "--quiet", "--depth", "1", address, "HEAD")
            _git("reset", "--quiet", "--hard", "FETCH_HEAD")
        check()
    except SkillError as error:
        if before is None:
            raise
        _git("reset", "--quiet", "--hard", before)
        return f"Skills: not updated, so the app uses version {before[:7]}. {error}"
    return f"Skills: up to date, version {_git('rev-parse', 'HEAD')[:7]}"


def _address() -> str:
    try:
        known = json.loads(SUBSCRIPTION.read_text(encoding="utf-8"))["extraKnownMarketplaces"]
        repository = known[MARKETPLACE]["source"]["repo"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise SkillError(f"{SUBSCRIPTION.name} does not say where the skills are") from error
    if not re.fullmatch(r"[\w-]+/[\w.-]+", str(repository)):
        raise SkillError(f"{SUBSCRIPTION.name} does not name a GitHub repository: {repository}")
    return f"https://github.com/{repository}.git"


def _download(address: str) -> None:
    HOME.parent.mkdir(parents=True, exist_ok=True)
    # Somewhere else first, so that a cut download is never used.
    new = Path(tempfile.mkdtemp(prefix="download-", dir=HOME.parent)) / HOME.name
    _git("clone", "--quiet", "--depth", "1", address, str(new), folder=HOME.parent)
    new.replace(HOME)
    new.parent.rmdir()


def _git(*arguments: str, folder: Path | None = None) -> str:
    program = shutil.which("git")
    if program is None:
        raise SkillError("Git is not installed")
    try:
        done = subprocess.run(  # noqa: S603 - our own command, without a shell
            [program, *arguments],
            cwd=folder or HOME,
            env=os.environ | {"GIT_TERMINAL_PROMPT": "0"},  # never waits for a password
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=SECONDS,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as error:
        raise SkillError("The download of the skills took too long") from error
    if done.returncode:
        raise SkillError(f"Git said: {done.stderr.strip()[-300:]}")
    return done.stdout.strip()
