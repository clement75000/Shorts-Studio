"""Moves the files of the app to the folder that the owner chose.

Everything is copied and checked first. Only then does the app use the new folder, and only after
that are the old files deleted. Whatever stops it, one of the two folders is always whole, and the
next start goes on.
"""

import hashlib
import json
import os
import shutil
import sqlite3
import stat
import subprocess
from collections.abc import Collection, Iterable, Mapping, Sequence
from contextlib import closing, nullcontext, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from shorts_studio import folders
from shorts_studio.database import transaction
from shorts_studio.folders import DATABASE, MARKER, Choice, FolderError, Folders
from shorts_studio.worker import only_worker

LOCKS = ("worker.lock", "worker.lock-journal")
DATABASE_PARTS = (f"{DATABASE}-wal", f"{DATABASE}-shm")  # the copy of the database includes them
# Many files, and none of them names a folder of the app.
WITHOUT_PATHS = ("frames", "models", "skills", "concepts", "universes", "blender-test")


@dataclass(frozen=True)
class Moved:
    """A file that has a checked copy, as it was when it was copied."""

    old: str
    new: str
    size: int
    time: int  # of its last change, in nanoseconds

    def is_unchanged(self) -> bool:
        now = os.stat(self.old)
        newest = Path(f"{self.old}-wal")  # changes that SQLite did not put in the database yet
        if newest.name == DATABASE_PARTS[0] and newest.exists() and newest.stat().st_size:
            return False
        return (now.st_size, now.st_mtime_ns) == (self.size, self.time)


def ready() -> Folders:
    """The folder to use, after the move that the owner asked for. Call it before anything else."""
    choice = folders.read()
    if choice.folder is None or choice.move_to:
        try:
            _move(choice)
        except (FolderError, OSError, sqlite3.Error) as error:
            if choice.folder is None:
                raise FolderError(
                    f"The files could not be moved, and nothing was deleted. {error}\n"
                    'Choose another folder with: shorts-studio folder "D:\\Videos\\Shorts-Studio"'
                ) from error
            print(f"The files were not moved, so the app uses the same folder as before. {error}")
    found = folders.current()
    (found.data / MARKER).unlink(missing_ok=True)
    found.concepts.mkdir(exist_ok=True)
    if folders.read().delete:
        _delete_old()
    return found


# --- The copy ---------------------------------------------------------------------------------


def _move(choice: Choice) -> None:
    target = folders.check(choice.move_to or str(folders.first_choice()), choice)
    places = folders.old_places(choice)
    if choice.delete:
        _delete_old()
        if folders.read().delete:  # its list must not be lost
            raise FolderError("Some files of the last move are still in use")
    main = places.get(Path())
    with only_worker(main) if main else nullcontext():
        target.mkdir(parents=True, exist_ok=True)
        (target / MARKER).write_text("The app is copying its files here.", encoding="utf-8")
        if places:
            print(f"Copying your files to {target}. This can take a few minutes.")
        shared = _shared_with_git() if choice.folder is None else set()
        moved = []
        for place, folder in places.items():
            moved += _copy(folder, target / place, shared)
        changes = {str(folder.resolve()): str(target / place) for place, folder in places.items()}
        correct_paths(target, changes)
        _note_moved([str(folder) for folder in places.values()], moved)
        folders.save(Choice(str(target), delete=bool(places)))
    if places:
        print(f"Your files are now in {target}")


def _copy(folder: Path, target: Path, keep: Collection[Path]) -> list[Moved]:
    """Copies a folder. Returns what may be deleted from it, which is not what is in `keep`."""
    moved = []
    for place, _, _ in os.walk(folder):  # also the empty folders: a saved path can name one
        (target / Path(place).relative_to(folder)).mkdir(parents=True, exist_ok=True)
    for old in [*folders.files_in(folder)]:
        name = old.relative_to(folder)
        if str(name) in (*LOCKS, *DATABASE_PARTS):
            continue
        new = target / name
        if str(name) == DATABASE:
            _copy_database(old, new)
            before = old.stat()
        else:
            before = old.stat()
            _copy_file(old, new)
        if old.resolve() not in keep:
            moved.append(Moved(str(old), str(new), before.st_size, before.st_mtime_ns))
    return moved


def _copy_file(old: Path, new: Path) -> None:
    wanted = _digest(old)
    if new.is_file() and _digest(new) == wanted:
        return  # from a move that was cut
    part = new.with_name(f"{new.name}.part")
    _remove(part)
    shutil.copy2(old, part)
    if _digest(part) != wanted:
        raise FolderError(f"The copy of this file is not the same: {old}")
    _remove(new)
    part.replace(new)


def _copy_database(old: Path, new: Path) -> None:
    """Through SQLite, because the newest changes can still be in a second file."""
    for path in (new, *(new.with_name(name) for name in DATABASE_PARTS)):
        _remove(path)
    with closing(sqlite3.connect(old)) as source, closing(sqlite3.connect(new)) as copy:
        source.backup(copy)
        if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise FolderError("The copy of the database is damaged")


def _digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _shared_with_git() -> set[Path]:
    """The series that Git keeps stay in the project too. Git itself will remove them."""
    program, project = shutil.which("git"), folders.PROJECT
    places = [project / name for name in ("concepts", "universes")]
    if program:
        done = subprocess.run(  # noqa: S603 - our own command, without a shell
            [program, "ls-files", "-z", *(place.name for place in places)],
            cwd=project,
            capture_output=True,
            encoding="utf-8",
        )
        if not done.returncode:
            return {(project / name).resolve() for name in done.stdout.split("\0") if name}
    # Not sure, so everything stays.
    found = [place for place in places if place.is_dir()]
    return {path.resolve() for place in found for path in folders.files_in(place)}


# --- The paths that are saved in the files ----------------------------------------------------


def correct_paths(data: Path, changes: Mapping[str, str]) -> None:
    """Steps save whole paths. This gives them the new folder, in the copy only."""
    used: dict[str, str] = {}
    database = data / DATABASE
    if database.is_file():
        with closing(sqlite3.connect(database, autocommit=True)) as connection:
            with transaction(connection):
                rows = connection.execute("SELECT id, input, output FROM attempts").fetchall()
                for number, *texts in rows:
                    fresh = [_corrected(text, changes, used) for text in texts]
                    if fresh != texts:
                        connection.execute(
                            "UPDATE attempts SET input = ?, output = ? WHERE id = ?",
                            (*fresh, number),
                        )
    for path in _with_paths(data):
        try:
            text = path.read_text(encoding="utf-8")
            fresh = _corrected(text, changes, used)
        except ValueError:
            continue  # cut or not JSON, so no step can read it
        if fresh != text:
            folders.write_whole(path, fresh)
    lost = [new for old, new in used.items() if os.path.exists(old) and not os.path.exists(new)]
    if lost:
        raise FolderError(f"This file is missing in the new folder: {lost[0]}")


def _with_paths(data: Path) -> Iterable[Path]:
    for item in sorted(data.iterdir()):
        if item.is_dir() and item.name not in WITHOUT_PATHS:
            yield from item.rglob("*.json")


def _corrected(text: str | None, changes: Mapping[str, str], used: dict[str, str]) -> str | None:
    """The same text if there is nothing to correct, with its own spaces and lines."""
    if text is None:
        return None
    value = json.loads(text)
    fresh = _replaced(value, changes, used)
    return text if fresh == value else json.dumps(fresh)


def _replaced(value: Any, changes: Mapping[str, str], used: dict[str, str]) -> Any:
    if isinstance(value, dict):
        return {name: _replaced(item, changes, used) for name, item in value.items()}
    if isinstance(value, list):
        return [_replaced(item, changes, used) for item in value]
    if isinstance(value, str):
        for old, new in changes.items():
            start, rest = os.path.normcase(value[: len(old)]), value[len(old) :]
            if start == os.path.normcase(old) and (not rest or rest[0] in "\\/"):
                used[value] = new + rest
                return used[value]
    return value


# --- The old files ----------------------------------------------------------------------------


def _list_of_moved() -> Path:
    return folders.SETTINGS.with_name("moved.json")


def _note_moved(places: Sequence[str], moved: Sequence[Moved]) -> None:
    listed = {"folders": places, "files": [vars(one) for one in moved]}
    folders.write_whole(_list_of_moved(), json.dumps(listed))


def _delete_old() -> None:
    """Deletes exactly the files that have a checked copy. Anything else stays."""
    path = _list_of_moved()
    saved = json.loads(path.read_text(encoding="utf-8"))
    locked, changed = [], []
    for one in [Moved(**item) for item in saved["files"]]:
        try:
            if one.is_unchanged() and os.path.exists(one.new):
                _remove(Path(one.old))
            else:
                changed.append(one)
        except FileNotFoundError:
            pass  # deleted before the last start was cut
        except OSError:
            locked.append(one)
    for folder in saved["folders"]:
        _tidy(Path(folder))
    for one in changed[:5]:
        print(f"This old file changed after the move, so it was not deleted: {one.old}")
    for one in locked[:5]:
        print(f"This old file is in use. The app deletes it at its next start: {one.old}")
    choice = folders.read()
    if locked:
        _note_moved(saved["folders"], locked)
    else:
        folders.save(Choice(choice.folder, choice.move_to))
        path.unlink(missing_ok=True)


def _tidy(folder: Path) -> None:
    """Removes the folders that the move emptied."""
    if not (folder / DATABASE).exists():
        for name in (*LOCKS, *DATABASE_PARTS):
            with suppress(OSError):
                (folder / name).unlink()
    for place, _, _ in os.walk(folder, topdown=False):
        with suppress(OSError):
            os.rmdir(place)  # refuses a folder that still holds something


def _remove(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except PermissionError:  # Git makes some of its files read-only
        path.chmod(stat.S_IWRITE)
        path.unlink()


# --- Without the dashboard --------------------------------------------------------------------


def choose(text: str) -> str:
    """The `folder` command. Returns what the owner should know."""
    choice = folders.read()
    if choice.folder is None or Path(choice.folder).is_dir():
        target = folders.ask_for_move(text)
        return f"The files move to {target} at the next start of the app"
    # The old folder is gone, so there is nothing to move: its files must already be there.
    target = Path(text.strip().strip('"'))
    if not target.is_absolute() or not (target / DATABASE).is_file():
        raise FolderError(f"There is no {DATABASE} in this folder, so your videos are not there")
    target = target.resolve()
    with only_worker(target):
        correct_paths(target, {choice.folder: str(target)})
        folders.save(Choice(str(target)))
    return f"The app uses {target}"
