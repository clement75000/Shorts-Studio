"""The universe of a concept: a world with its own rules, shared by all its videos.

The universe-architect skill checks it and makes one package of rules for each kind of work. This
file only reads these packages, and describes the universe for the dashboard. `universe_step.py`
proposes one to the owner.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn

from shorts_studio import styles
from shorts_studio.settings import ConceptError

FORMAT = "universe-context/1"
LOOK = "look.json"  # only if the owner asked for another style than the concept's settings
# The work it is for, and the steps that get it:
WRITING = "screenwriting"  # ideas and script
CAMERA = "motion"  # shot list
PICTURES = "video"  # 3D work and art director
SOUND = "sound"  # voices and soundtrack: a short version that the app makes from two packages
OTHER_STYLE = """\
This video has another style than the one that the visual rules of this universe were written for.
The look and the style guide of the task win over those rules.
"""
PACKAGES = (WRITING, CAMERA, PICTURES)
# What the short version for the sound says about each character, place and object.
HEARD = {
    "characters": ("name", "role", "canonical", "personality", "voice"),
    "locations": ("name", "canonical", "ambience"),
    "objects": ("name", "canonical", "sound"),
}

BIBLE = "BIBLE.md"  # every rule in words, made by the skill
CAST = {"characters": "Characters", "locations": "Places", "objects": "Objects"}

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
    rules_for: int | None = None  # the saved style that its visual rules were written for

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
    packages[SOUND] = _for_sound(packages[WRITING], packages[PICTURES])
    return Universe(
        folder.name,
        str(canon.get("name")),
        str(canon.get("version")),
        packages,
        folder,
        _look(folder),
        styles.rules_note(folder).get("style"),
    )


def _for_sound(writing: str, pictures: str) -> str:
    """What can be heard, and every rule of the universe. Most of the others are about pictures."""
    story, whole = json.loads(writing), json.loads(pictures)
    world, rules = _part(whole, "global"), _part(_part(whole, "global"), "rules")
    if "sound" not in rules:
        return pictures  # another kind of package: too much is better than a missing rule
    kept = {
        "identity": world.get("identity"),
        **{part: _only_rules(world, part) for part in ("anchors", "forbidden")},
        "sound": rules["sound"],
    }
    for kind, names in HEARD.items():
        records = _part(_part(whole, "entities"), kind)
        told = _part(_part(story, "entities"), kind)
        kept[kind] = {
            id: {name: both[name] for name in names if name in both}
            | {"forbidden": _only_rules(both, "forbidden")}
            for id, record in records.items()
            if isinstance(record, dict) and (both := record | _part(told, id))
        }
    return json.dumps(kept, ensure_ascii=False, separators=(",", ":"))


def _only_rules(record: dict[str, Any], name: str) -> dict[str, Any]:
    """Without the checks and the words for image models, which nobody can use for a sound."""
    return {
        id: {key: one[key] for key in ("level", "rule") if key in one}
        if isinstance(one, dict) and "rule" in one
        else one
        for id, one in _part(record, name).items()
    }


def describe(folder: Path) -> dict[str, Any]:
    """What the owner sees of a universe. A part that it does not use stays empty."""
    canon = _read(folder, "universe.json")
    identity, visual = _part(canon, "identity"), _part(canon, "visual")
    palette = _part(_part(visual, "color"), "palette")
    anchors = _parts(canon, "anchors")
    return {
        "id": folder.name,
        "name": canon.get("name", folder.name),
        "version": canon.get("version", ""),
        "premise": identity.get("premise", ""),
        "law": identity.get("concept", ""),
        "style": visual.get("style", ""),
        "feeling": identity.get("vision", ""),
        "tone": identity.get("tone", ""),
        "anchors": [anchor["rule"] for anchor in anchors if anchor["level"] == "essential"],
        "free": [variable["rule"] for variable in _parts(canon, "variables")],
        "palette": [
            {"name": name, "hex": color["hex"], "role": color["role"]}
            for name, color in palette.items()
            if isinstance(color, dict)
        ],
        "never": [ban["rule"] for ban in _parts(canon, "forbidden")],
        "cast": {title: found for kind, title in CAST.items() if (found := _cast(folder, kind))},
    }


def _cast(folder: Path, kind: str) -> list[dict[str, str]]:
    """The characters, places or objects that come back in every video."""
    records = [
        _read(folder, f"{kind}/{path.name}") for path in sorted(folder.glob(f"{kind}/*.json"))
    ]
    return [
        {"name": record.get("name", record["id"]), "what": record.get("canonical", "")}
        for record in records
    ]


def _part(record: dict[str, Any], name: str) -> dict[str, Any]:
    found = record.get(name)
    return found if isinstance(found, dict) else {}


def _parts(record: dict[str, Any], name: str) -> list[dict[str, Any]]:
    """The entries of a part, without the words that say why a part is not used."""
    return [entry for entry in _part(record, name).values() if isinstance(entry, dict)]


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
