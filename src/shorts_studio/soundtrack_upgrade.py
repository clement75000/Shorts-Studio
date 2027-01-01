"""Gives the soundtrack step to the series that were made before it existed, once.

A series needs a voice and the texts step, like those that the app makes now. The file of the
concept is copied to `backups/concepts` first. A note remembers that this was done: the owner may
take the step away from a series afterwards.
"""

import re
import shutil
import tomllib
from contextlib import closing
from pathlib import Path

from shorts_studio.database import open_database
from shorts_studio.folders import Folders
from shorts_studio.store import Store

STEP, BEFORE = "soundtrack", "preview"
DONE = "every-series-has-the-step.txt"
LINE = re.compile(r'^(\s*)"preview",', re.MULTILINE)


def run(home: Folders) -> list[str]:
    """Returns the concepts that were changed."""
    done = home.data / "music" / DONE
    if done.is_file():
        return []
    changed = [
        path.parent.name for path in home.concepts.glob("*/concept.toml") if _add(path, home)
    ]
    if home.database.is_file():
        with closing(open_database(home.database)) as connection:
            store = Store(connection)
            for project in store.projects():
                if project.concept in changed:
                    store.add_step(project.id, STEP)
    for name in changed:
        print(f"{name}: its videos now get music and sound effects")
    done.parent.mkdir(parents=True, exist_ok=True)
    done.write_text("Delete this file to add the soundtrack step to older series again.", "utf-8")
    return changed


def _add(path: Path, home: Folders) -> bool:
    text = path.read_text(encoding="utf-8")
    try:
        steps = tomllib.loads(text).get("steps", [])
    except tomllib.TOMLDecodeError:
        return False  # the app shows this problem by itself
    if STEP in steps or not {"voice", "texts", BEFORE} <= set(steps):
        return False
    new, count = LINE.subn(rf'\1"{STEP}",\n\g<0>', text)
    if count != 1 or STEP not in tomllib.loads(new)["steps"]:
        return False
    backup = home.data / "backups" / "concepts" / f"{path.parent.name}-before-soundtrack.toml"
    backup.parent.mkdir(parents=True, exist_ok=True)
    if not backup.exists():
        shutil.copy2(path, backup)
    changed = path.with_name("concept.toml.new")
    changed.write_text(new, encoding="utf-8")
    changed.replace(path)
    return True
