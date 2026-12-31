"""Draws the animated texts of a video with Remotion, on the owner's computer.

The project in `remotion/` turns a design, which is code, into transparent pictures. Claude may
write a design but runs nothing: the app reads the code first, then runs it in a page that
reaches no other address. No other file starts Remotion.
"""

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from shorts_studio.claude_code import ALLOWED_VARIABLES
from shorts_studio.modules import BadDesign, Paused, TextsError
from shorts_studio.node import ToolError, check_node
from shorts_studio.paths import REMOTION
from shorts_studio.processes import awake, tie_to_app
from shorts_studio.series import read_look, settings_of

log = logging.getLogger(__name__)

SCRIPT = REMOTION / "render.mjs"
LOCK = REMOTION / "package-lock.json"
PACKAGES = REMOTION / "node_modules"
MARK = "shorts-studio.txt"  # in the packages: which list of them is installed
MINUTES = 20  # for one video; a 30-second one takes less than one
INSTALL_MINUTES = 15
INSTALL = r".\.venv\Scripts\shorts-studio.exe texts install"


class Remotion:
    def __init__(self, data: Path):
        self._data = data
        self._closing = threading.Event()

    def stop(self) -> None:
        """The app is closing: stops at once. The step makes these pictures again later."""
        self._closing.set()

    def check(self, design: Path | None, texts: Mapping[str, Any], folder: Path) -> list[str]:
        """Measures every picture of a design. Returns what a viewer could not read."""
        return self._run("check", design, texts, folder, folder / "check")["mistakes"]

    def stills(
        self,
        design: Path | None,
        texts: Mapping[str, Any],
        folder: Path,
        frames: Sequence[int],
        percent: int,
    ) -> list[Path]:
        out = folder / "stills"
        wanted = sorted({frame - 1 for frame in frames})  # the first picture is 0 in Remotion
        self._run("render", design, texts, folder, out, percent=percent, frames=wanted)
        return [_picture(out, frame) for frame in frames]

    def render(
        self, design: Path | None, texts: Mapping[str, Any], folder: Path, percent: int = 100
    ) -> Path:
        done = self._data / "texts" / _key(design, texts, percent)
        if not done.is_dir():
            new = done.with_name(f"{done.name}.new")
            self._run("render", design, texts, folder, new, percent=percent)
            missing = [n for n in range(1, texts["frames"] + 1) if not _picture(new, n).is_file()]
            if missing:
                raise TextsError(f"{len(missing)} pictures of the texts are missing")
            new.replace(done)  # only a complete folder gets its name
        return done

    def _run(
        self,
        command: str,
        design: Path | None,
        texts: Mapping[str, Any],
        folder: Path,
        out: Path,
        **options: Any,
    ) -> dict[str, Any]:
        check_installed()
        folder.mkdir(parents=True, exist_ok=True)
        job, answer = folder / f"{command}.json", folder / f"{command}-answer.json"
        answer.unlink(missing_ok=True)
        what = {"design": str(design.resolve()) if design else None, "texts": texts}
        what["look"] = read_look(design) if design else {}
        what |= {"out": str(out.resolve()), "answer": str(answer.resolve())} | options
        job.write_text(json.dumps(what), encoding="utf-8")
        said = folder / f"{command}.txt"
        code = self._start([command, str(job.resolve())], said)
        text = said.read_text(encoding="utf-8", errors="replace")
        if code or not answer.is_file():
            if refused := re.search(r"^TEXTS REFUSED: (.+)", text, re.MULTILINE | re.DOTALL):
                raise BadDesign(refused[1].strip())
            if stopped := re.search(r"^TEXTS STOPPED: (.+)", text, re.MULTILINE | re.DOTALL):
                raise BadDesign(f"It stops: {stopped[1].strip()[:1500]}")
            raise TextsError(f"Remotion stopped. The details are in {said}")
        return json.loads(answer.read_text(encoding="utf-8"))

    def _start(self, arguments: list[str], said: Path) -> int:
        if self._closing.is_set():
            raise Paused("The app was closed")
        with said.open("w", encoding="utf-8") as output, awake():
            process = subprocess.Popen(  # noqa: S603 - our own command, without a shell
                [_node(), str(SCRIPT), *arguments],
                cwd=REMOTION,
                env=_environment(),
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                creationflags=_apart(),
            )
            tie = tie_to_app(process)  # also stops its browser
            end = time.monotonic() + MINUTES * 60
            try:
                while process.poll() is None:
                    if self._closing.wait(0.1):
                        raise Paused("The app was closed. The texts are drawn again later")
                    if time.monotonic() > end:
                        raise BadDesign(f"It takes more than {MINUTES} minutes to draw")
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                if tie:
                    tie.close()
        return process.returncode


def is_installed() -> bool:
    mark = PACKAGES / MARK
    return mark.is_file() and mark.read_text(encoding="utf-8") == _wanted()


def check_installed() -> None:
    if not is_installed():
        raise TextsError(f"Remotion, which draws the texts, is not installed. Run: {INSTALL}")


def install() -> None:
    """Gets the exact packages of the project, then the browser that draws the pictures."""
    _node()
    npm = shutil.which("npm")
    if npm is None:
        raise TextsError("npm, which comes with Node.js, was not found")
    # Packages may not run their own scripts on this computer.
    _install_with([npm, "ci", "--ignore-scripts", "--no-fund", "--no-audit"])
    _install_with([_node(), str(SCRIPT), "install"])
    (PACKAGES / MARK).write_text(_wanted(), encoding="utf-8")


def prepare(show=print) -> bool:
    """Installs Remotion if it is missing or if its version changed. Never stops the app."""
    if is_installed():
        return True
    show("Installing Remotion, which draws the texts. This can take a few minutes, once.")
    try:
        install()
    except TextsError as error:
        show(f"Remotion: not installed, so the texts cannot be drawn. {error}")
        return False
    show("Remotion: ready")
    return True


def _install_with(command: list[str]) -> None:
    try:
        done = subprocess.run(  # noqa: S603 - fixed commands
            command,
            cwd=REMOTION,
            env=_environment(),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=INSTALL_MINUTES * 60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise TextsError(f"The installation did not finish: {error}") from error
    if done.returncode:
        raise TextsError(f"The installation failed: {(done.stderr or done.stdout).strip()[-500:]}")


def _node() -> str:
    try:
        return check_node()
    except ToolError as error:
        raise TextsError(str(error)) from error


def _wanted() -> str:
    return _digest(LOCK)


def _key(design: Path | None, texts: Mapping[str, Any], percent: int) -> str:
    """Another design, text, size or version of the kit gives other pictures."""
    made = hashlib.sha256(json.dumps(texts, sort_keys=True).encode())
    made.update(str(percent).encode())
    settings = settings_of(design) if design else None
    if settings and settings.is_file():
        made.update(settings.read_bytes())
    for path in (design, SCRIPT, LOCK, *sorted((REMOTION / "src").rglob("*.ts*"))):
        made.update(_digest(path).encode() if path else b"standard")
    return made.hexdigest()[:20]


def _digest(path: Path) -> str:
    """The same for Windows and GitHub, which may end lines in different ways."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _picture(folder: Path, number: int) -> Path:
    return folder / f"text_{number:04}.png"


def _environment() -> dict[str, str]:
    kept = {name: value for name, value in os.environ.items() if name.upper() in ALLOWED_VARIABLES}
    return kept | {"NO_COLOR": "1"}


def _apart() -> int:
    """Ctrl+C must stop the app, not the pictures that are being made."""
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
        subprocess, "CREATE_NEW_PROCESS_GROUP", 0
    )
