"""The saved styles of a universe: how the pictures of its videos look, in words and in code.

A universe holds them in `styles/<version>`. Each version has a `style.json`, with its name, its
guide and a few settings of the picture. It may have a `style.py` that Blender runs after the
scenes are built, and a `sample.png`, the picture that the owner approved. A version is never
changed or deleted: a new one is added, and `current.json` says which one new videos get. A video
keeps the version that its shot list was made with, so its look never changes halfway.
"""

import json
import re
import shutil
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, NoReturn

from shorts_studio.neutral import words_of_one_story
from shorts_studio.settings import ConceptError

FOLDER = "styles"
CURRENT = "current.json"
RULES_FILE = "rules.json"  # the version that the rules of the universe were written for
SETTINGS, CODE = "style.json", "style.py"
SAMPLE = "sample.png"  # the level that every video of this style must reach
PEOPLE = ("stylized", "realistic")  # the people of the 3D kit; each has its own file there
NEUTRAL_VIEW = "None"
# How Blender turns light into the colors of the picture.
VIEWS = ("Standard", "AgX", "Filmic", "Khronos PBR Neutral")
CONTRASTS = (
    NEUTRAL_VIEW,
    *(f"AgX - {name} Contrast" for name in ("Low", "Medium Low", "Medium High", "High")),
    "AgX - Punchy",
)
MOST_EXPOSURE = 3.0
LONGEST_HOLD = 4  # pictures; 2 is the rhythm of stop motion


@dataclass(frozen=True)
class Picture:
    """What the app sets for every picture. The rest belongs to the code of the style."""

    view: str = "AgX"
    contrast: str = "AgX - Medium High Contrast"
    exposure: float = 0.0
    reflections: bool = True
    hold: int = 1  # how many pictures in a row stay the same


@dataclass(frozen=True)
class Style:
    id: str  # stays the same when a style is improved
    name: str
    people: str  # one of PEOPLE
    lifelike: bool  # a viewer could take it for real: YouTube asks for a label
    look: str  # one sentence
    guide: str  # Markdown
    picture: Picture = field(default_factory=Picture)
    version: int = 0  # given by `save`
    folder: Path | None = None

    @property
    def code(self) -> Path | None:
        path = self.folder / CODE if self.folder else None
        return path if path and path.is_file() else None

    @property
    def sample(self) -> Path | None:
        path = self.folder / SAMPLE if self.folder else None
        return path if path and path.is_file() else None


def load(universe: Path, version: int | None = None) -> Style | None:
    """A version, or the current one. None if the universe has no saved style."""
    folder = universe / FOLDER
    if version is None:
        if not (folder / CURRENT).is_file():
            return None
        version = _read(folder / CURRENT).get("version")
        if type(version) is not int:
            _fail(folder / CURRENT, "it must name a version")
    place = folder / str(version)
    return _load(place, version)


def load_draft(folder: Path) -> Style:
    """A style that Claude is still making, outside the universe."""
    return _load(folder, 0)


def write_draft(folder: Path, style: Style) -> None:
    text = json.dumps(_settings(style, 0), ensure_ascii=False, indent=2)
    (folder / SETTINGS).write_text(text, encoding="utf-8")


def _settings(style: Style, version: int) -> dict[str, Any]:
    saved = asdict(style) | {"version": version}
    del saved["folder"]
    return saved


def _load(place: Path, version: int) -> Style:
    given = _read(place / SETTINGS)
    if given.pop("version", None) != version:
        _fail(place / SETTINGS, "it has the number of another version")
    try:
        picture = Picture(**given.pop("picture"))
        style = Style(**given, picture=picture, version=version, folder=place)
    except (KeyError, TypeError) as error:
        _fail(place / SETTINGS, f"a setting is missing or unknown ({error})")
    if problems := find_problems(style):
        _fail(place / SETTINGS, problems[0])
    return style


def rules_note(universe: Path) -> dict[str, Any]:
    """What `style_rules.py` changed in the universe for a style. Empty if it never did."""
    path = universe / FOLDER / RULES_FILE
    return _read(path) if path.is_file() else {}


def versions(universe: Path) -> list[int]:
    """The saved versions, oldest first."""
    folder = universe / FOLDER
    if not folder.is_dir():
        return []
    return sorted(int(item.name) for item in folder.iterdir() if item.name.isdecimal())


def save(
    universe: Path, style: Style, code: str | None = None, sample: Path | None = None
) -> Style:
    """Adds a version and makes it the current one. The earlier ones stay as they are."""
    if problems := [*find_problems(style), *code_problems(code)]:
        raise ConceptError(f"This style cannot be saved: {' '.join(problems)}")
    folder = universe / FOLDER
    folder.mkdir(exist_ok=True)
    version = max(versions(universe), default=0) + 1
    # Somewhere else first, so that a cut copy is never used.
    waiting = Path(tempfile.mkdtemp(prefix=".new-", dir=folder))
    try:
        made = waiting / str(version)
        made.mkdir()
        text = json.dumps(_settings(style, version), ensure_ascii=False, indent=2)
        (made / SETTINGS).write_text(text, encoding="utf-8")
        if code is not None:
            (made / CODE).write_text(code, encoding="utf-8")
        if sample is not None:
            shutil.copyfile(sample, made / SAMPLE)
        made.replace(folder / str(version))
    finally:
        shutil.rmtree(waiting, ignore_errors=True)
    return choose(universe, version)


def choose(universe: Path, version: int) -> Style:
    """Makes a saved version the one of new videos, also to go back to an earlier one."""
    style = load(universe, version)
    current = universe / FOLDER / CURRENT
    new = current.with_name(f"{CURRENT}.new")
    new.write_text(json.dumps({"version": version}), encoding="utf-8")
    new.replace(current)
    return style


# --- Checks -----------------------------------------------------------------------------------


def find_problems(style: Style) -> list[str]:
    """What is wrong with the settings, in plain words."""
    texts = {name: getattr(style, name) for name in ("id", "name", "people", "look", "guide")}
    if wrong := [n for n, text in texts.items() if not isinstance(text, str) or not text.strip()]:
        return [f"{name} must be a text that is not empty." for name in wrong]
    problems = []
    if not re.fullmatch(r"[a-z][a-z0-9-]*", style.id) or style.id in PEOPLE:
        problems.append(
            "id must have only small letters, digits and dashes, and may not be"
            f" {' or '.join(PEOPLE)}."
        )
    if style.people not in PEOPLE:
        problems.append(f"people must be one of: {', '.join(PEOPLE)}.")
    if type(style.lifelike) is not bool:
        problems.append("lifelike must be true or false.")
    if found := words_of_one_story(f"{style.name}\n{style.look}\n{style.guide}"):
        problems.append(f"A style may not belong to one time or story: {', '.join(found)}.")
    return problems + _picture_problems(style.picture)


def _picture_problems(picture: Picture) -> list[str]:
    problems = []
    if picture.view not in VIEWS:
        problems.append(f"view must be one of: {', '.join(VIEWS)}.")
    if picture.contrast not in CONTRASTS:
        problems.append(f"contrast must be one of: {', '.join(CONTRASTS)}.")
    elif picture.contrast != NEUTRAL_VIEW and picture.view != "AgX":
        problems.append(f"contrast must be {NEUTRAL_VIEW} unless view is AgX.")
    light = picture.exposure
    if type(light) not in (int, float) or not -MOST_EXPOSURE <= light <= MOST_EXPOSURE:
        problems.append(f"exposure must be from -{MOST_EXPOSURE:g} to {MOST_EXPOSURE:g}.")
    if type(picture.reflections) is not bool:
        problems.append("reflections must be true or false.")
    if type(picture.hold) is not int or not 1 <= picture.hold <= LONGEST_HOLD:
        problems.append(f"hold must be a whole number from 1 to {LONGEST_HOLD}.")
    return problems


def code_problems(code: str | None) -> list[str]:
    """What can be seen without Blender. The engine then tries the code in a real scene."""
    if code is None:
        return []
    try:
        compile(code, CODE, "exec")
    except (SyntaxError, ValueError) as error:
        return [f"{CODE} cannot be read: {error}."]
    problems = []
    if not re.search(r"^def (improve|before_picture)\(", code, re.MULTILINE):
        problems.append(f"{CODE} needs a function improve(stage) or before_picture(stage, frame).")
    # Its numbers are sizes and colors, not years.
    if found := words_of_one_story(re.sub(r"\d+", " ", code)):
        problems.append(f"{CODE} may not belong to one time or story: {', '.join(found)}.")
    return problems


# --- For Blender ------------------------------------------------------------------------------


def what_matters(folder: Path) -> bytes:
    """What changes the pictures in a saved version. Its name and its guide do not."""
    code = folder / CODE
    picture = json.dumps(_read(folder / SETTINGS)["picture"], sort_keys=True).encode()
    return picture + (code.read_bytes() if code.is_file() else b"")


def for_artist(style: Style | None) -> list[str]:
    """Told to the one who builds the scenes, because the style's code runs after theirs."""
    if style is None or style.code is None:
        return []
    asks = [
        f"THE SAVED STYLE OF THIS SERIES\nThe app runs {style.code} after your code, in every shot"
        " and in every try, so your pictures already have the style. Read it first. It decides"
        " the finish of materials, the light and the colors of the picture. Give your things"
        " Principled BSDF materials with clear names and plain colors, so that it can work on"
        " them, and do not make the same effects again. Never change that file. If it has functions"
        " that build shapes, you may copy those into your code. If the style guide has a part about"
        " movement, every shot moves that way.\n"
    ]
    if style.sample:
        asks.append(
            f"THE LEVEL TO REACH: open {style.sample} with Read. The owner approved this picture."
            " Your shapes are as rich and as clean as these, with the same kind of colors, set,"
            " light and camera. It shows another story, so never take its things, its place or its"
            " time.\n"
        )
    return asks


# --- Files ------------------------------------------------------------------------------------


def _read(path: Path) -> dict[str, Any]:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        _fail(path, "this file is missing")
    except ValueError as error:
        _fail(path, f"this file cannot be read: {error}")
    if not isinstance(found, dict):
        _fail(path, "this file cannot be read")
    return found


def _fail(path: Path, problem: str) -> NoReturn:
    where = "/".join(path.parts[-4:])  # such as harbor/styles/1/style.json
    raise ConceptError(f"universes/{where.removeprefix('universes/')}: {problem}")
