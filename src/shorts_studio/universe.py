"""The universe of a concept: a world with its own rules, shared by all its videos.

The universe-architect skill checks it and makes one package of rules for each kind of work. This
file only reads these packages; `universe_step.py` proposes a universe to the owner.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn

from shorts_studio.settings import ConceptError

FORMAT = "universe-context/1"
LOOK = "look.json"  # only if the owner asked for another style than the concept's settings
# The work it is for, and the steps that get it:
WRITING = "screenwriting"  # ideas and script
CAMERA = "motion"  # shot list
PICTURES = "video"  # 3D work and art director
PACKAGES = (WRITING, CAMERA, PICTURES)

RULES = """\
Every video of this series happens in the universe below. Keep its essential anchors and its
prohibitions, and do not add to it. The rules of this task and the 3D kit win over it: if something
cannot be built, come as close as you can. Answer only in the format of this task, so do not answer
the package's own questions.
"""
REAL_EVENTS = """\
This series is about real events. The universe only decides how they are shown and told. It is not
a source: never take a person, an object, a place or an event from it.
"""


@dataclass(frozen=True)
class Look:
    """The style that the owner asked for. It replaces the one in the concept's settings."""

    style: str  # the kit's file with the people
    look: str
    guide: str


@dataclass(frozen=True)
class Universe:
    id: str
    name: str
    version: str
    packages: dict[str, str]  # JSON, by kind of work
    folder: Path
    look: Look | None = None

    def text(self, work: str, real_events: bool) -> str:
        rules = RULES + (REAL_EVENTS if real_events else "")
        return f"THE UNIVERSE: {self.name}\n{rules}\n{self.packages[work]}\n"


def load_universe(folder: Path) -> Universe:
    canon = _read(folder, "universe.json")
    packages, seen = {}, set()
    for work in PACKAGES:
        name = f"contexts/series-{work}.json"
        package = _read(folder, name)
        about = package.get("universe")
        if package.get("format") != FORMAT or package.get("client") != work or not about:
            _fail(folder, name, "this is not a package that the app can read")
        if about.get("id") != folder.name:
            _fail(folder, name, "this package is about another universe")
        if about.get("released") is not True:
            _fail(folder, name, "this universe is a draft. Approve and release it first")
        if about.get("version") != canon.get("version"):
            _fail(folder, name, "this package is out of date. Make it again")
        seen.add(about.get("digest"))
        packages[work] = json.dumps(package, ensure_ascii=False, separators=(",", ":"))
    if len(seen) > 1:
        _fail(folder, "contexts", "the packages come from different versions. Make them again")
    return Universe(
        folder.name,
        str(canon.get("name")),
        str(canon.get("version")),
        packages,
        folder,
        _look(folder),
    )


def _look(folder: Path) -> Look | None:
    if not (folder / LOOK).is_file():
        return None
    given = _read(folder, LOOK)
    texts = [given.get(name) for name in ("style", "look", "guide")]
    if len(given) != len(texts) or not all(isinstance(t, str) and t.strip() for t in texts):
        _fail(folder, LOOK, "it must have a style, a look and a guide, and nothing else")
    return Look(*texts)


def _read(folder: Path, name: str) -> dict[str, Any]:
    try:
        found = json.loads((folder / name).read_text(encoding="utf-8"))
    except FileNotFoundError:
        _fail(folder, name, "this file is missing")
    except ValueError as error:
        _fail(folder, name, f"this file cannot be read: {error}")
    if not isinstance(found, dict):
        _fail(folder, name, "this file cannot be read")
    return found


def _fail(folder: Path, name: str, problem: str) -> NoReturn:
    raise ConceptError(f"universes/{folder.name}/{name}: {problem}")
