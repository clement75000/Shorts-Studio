"""The folder that holds everything the app makes, which the owner chooses.

The choice is saved outside that folder and outside the project, beside the sign-in to Claude.
Another choice only notes a wish: `moving.py` moves the files at the next start of the app.
"""

import json
import os
import shutil
import subprocess
import sys
import uuid
from collections.abc import Iterator
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from shorts_studio.claude_code import settings_folder
from shorts_studio.paths import ROOT

SETTINGS = settings_folder().parent / "settings.json"
FIRST_CHOICE = Path("F:/Videos/Shorts-Studio")  # the owner's decision, 31 December 2026
PROJECT = ROOT  # nothing that the app makes may be saved in here
MARKER = "being-moved-here.txt"  # in a folder whose copy is not finished
DATABASE = "studio.db"
SPARE = 500_000_000  # bytes that must stay free after a move


class FolderError(Exception):
    """The folder cannot be used. The message is written for the owner."""


@dataclass(frozen=True)
class Folders:
    data: Path  # the folder that the owner chose

    @property
    def database(self) -> Path:
        return self.data / DATABASE

    @property
    def concepts(self) -> Path:
        return self.data / "concepts"

    @property
    def universes(self) -> Path:
        """The worlds that concepts can use."""
        return self.data / "universes"


@dataclass(frozen=True)
class Choice:
    folder: str | None = None  # None until the files left the project
    move_to: str | None = None
    delete: bool = False  # the files that were moved are still to be deleted from the old folder


def read() -> Choice:
    try:
        saved = json.loads(SETTINGS.read_text(encoding="utf-8"))
        return Choice(saved["folder"], saved["move_to"], saved["delete"])
    except FileNotFoundError:
        return Choice()
    except (OSError, ValueError, KeyError, TypeError) as error:
        # Never guess: another folder would look like a studio that lost its videos.
        raise FolderError(f"{SETTINGS} cannot be read: {error}") from error


def save(choice: Choice) -> None:
    write_whole(SETTINGS, json.dumps(asdict(choice), indent=2))


def write_whole(path: Path, text: str) -> None:
    """Replaces a file in one go, so that it is never half written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f"{path.name}.new")
    new.write_text(text, encoding="utf-8")
    new.replace(path)


def first_choice() -> Path:
    if Path(FIRST_CHOICE.anchor).is_dir():
        return FIRST_CHOICE
    return Path.home() / "Videos" / "Shorts-Studio"


def current() -> Folders:
    """The folder in use. It is never created here: a missing one is probably on another drive."""
    choice = read()
    if choice.folder is None:
        raise FolderError("Start the app once first, so that it makes its folder")
    folder = Path(choice.folder)
    if not folder.is_dir():
        raise FolderError(
            f"The folder of your videos is missing: {folder}\n"
            "Connect its drive, then start the app again. If it is somewhere else now, run:"
            ' shorts-studio folder "its new place"'
        )
    return Folders(folder)


def ask_for_move(text: str) -> Path:
    """Notes where the owner wants the files. They move at the next start."""
    choice = read()
    target = check(text, choice)
    save(replace(choice, move_to=str(target)))
    return target


def cancel_move() -> None:
    choice = read()
    if choice.folder is not None:
        save(replace(choice, move_to=None))


def check(text: str, choice: Choice) -> Path:
    """The folder that the owner named, if the files can move there."""
    text = text.strip().strip('"')
    if not text or not Path(text).is_absolute():
        raise FolderError(r"Write the whole path of the folder, such as D:\Videos\Shorts-Studio")
    try:
        target = Path(text).resolve()
        old = Path(choice.folder).resolve() if choice.folder else None
        _check_place(target, old)
        needed = SPARE + sum(_size(folder) for folder in old_places(choice).values())
        free = shutil.disk_usage(nearest(target)).free
        if free < needed:
            raise FolderError(
                f"This drive has {free / 1e9:.1f} GB free, and the move needs {needed / 1e9:.1f} GB"
            )
        _check_writable(target)
    except (OSError, ValueError) as error:
        raise FolderError(f"This folder cannot be used: {error}") from error
    return target


def _check_place(target: Path, old: Path | None) -> None:
    if target == old:
        raise FolderError("The files are already in this folder")
    if target.is_relative_to(PROJECT.resolve()):
        raise FolderError("Choose a folder outside the project of the app")
    if old and (target.is_relative_to(old) or old.is_relative_to(target)):
        raise FolderError("Choose a folder that is not inside the folder of now, or around it")
    if target.exists() and not target.is_dir():
        raise FolderError("This is a file. Choose a folder")
    if target.is_dir() and any(target.iterdir()) and not (target / MARKER).is_file():
        raise FolderError("This folder is not empty. Choose an empty one, or a name for a new one")


def _check_writable(target: Path) -> None:
    trial = nearest(target) / f".shorts-studio-{uuid.uuid4().hex}"
    trial.mkdir()
    trial.rmdir()


def nearest(folder: Path) -> Path:
    """The folder itself, or the first one around it that exists."""
    for place in (folder, *folder.parents):
        if place.is_dir():
            return place
    raise FolderError(f"The drive {folder.anchor} does not exist")


def old_places(choice: Choice) -> dict[Path, Path]:
    """Every folder to move, by its place in the new one."""
    if choice.folder:
        return {Path(): Path(choice.folder)}
    # Before the owner could choose, the files were in the project itself.
    places = {Path(): PROJECT / "data"}
    places |= {Path(name): PROJECT / name for name in ("concepts", "universes")}
    return {place: folder for place, folder in places.items() if folder.is_dir()}


def files_in(folder: Path) -> Iterator[Path]:
    """Every file. A link could lead out of the folder, so nothing is moved if there is one."""
    for place, names, files in os.walk(folder, onerror=_stop):
        for name in (*names, *files):
            path = Path(place, name)
            if path.is_symlink() or path.is_junction():
                raise FolderError(f"The app does not move links. Remove this one first: {path}")
        yield from (Path(place, name) for name in files)


def _stop(error: OSError) -> None:
    raise error


def _size(folder: Path) -> int:
    return sum(path.stat().st_size for path in files_in(folder))


# A window of this app itself, in its own process: a web page may not know where a folder is.
WINDOW = """
import sys, tkinter
from tkinter import filedialog
window = tkinter.Tk()
window.withdraw()
window.attributes("-topmost", True)
chosen = filedialog.askdirectory(parent=window, title="Folder for Shorts Studio",
    initialdir=sys.argv[1], mustexist=False)
sys.stdout.buffer.write(chosen.encode())
"""


def choose_in_a_window(start: str) -> str:
    """Opens the folder window of Windows. Returns an empty text if the owner closes it."""
    done = subprocess.run(  # noqa: S603 - our own code; the folder is only an argument
        [sys.executable, "-I", "-c", WINDOW, start],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=600,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if done.returncode:
        raise FolderError("The window could not be opened. Write the path of the folder instead")
    chosen = done.stdout.decode()
    return str(Path(chosen)) if chosen else ""
