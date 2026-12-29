"""Reads concepts from their folders, and explains mistakes in plain words.

A concept is a folder of settings. Adding one never needs a change to the pipeline.
"""

import re
import string
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn

from shorts_studio.steps import check_steps

# No concept can leave these out, so none can skip the owner's approval of the video.
REQUIRED_STEPS = (
    "idea",
    "shot_list",
    "preview",
    "render",
    "edit",
    "details",
    "final_approval",
    "publish",
)
# The Claude steps that read a prompt, and the $names that the prompt may use.
PROMPTS = {
    "idea": ("theme", "shortest", "longest"),
    "fact_check": ("title", "story", "opening", "end_point", "caution"),
    "script": ("title", "story", "opening", "end_point"),
}
LONGEST_SHORT = 180  # seconds; YouTube treats longer videos as normal ones


class ConceptError(Exception):
    """A concept's settings are wrong. The message names the file and the problem."""


@dataclass(frozen=True)
class Criterion:
    """One question used to score story ideas."""

    name: str
    question: str
    weight: int


@dataclass(frozen=True)
class Concept:
    id: str  # the folder's name, saved with each video
    folder: Path
    name: str
    summary: str
    look: str
    steps: tuple[str, ...]
    shortest: int  # seconds
    longest: int
    width: int  # pixels
    height: int
    scoring: tuple[Criterion, ...]

    def prompt(self, step: str, **values: Any) -> str:
        """The concept's own instructions for Claude, with $names replaced by their values."""
        path = self.folder / "prompts" / f"{step}.md"
        try:
            return string.Template(path.read_text(encoding="utf-8")).substitute(values)
        except FileNotFoundError:
            problem = "this file is missing"
        except KeyError as error:
            problem = f"${error.args[0]} is not one of: {', '.join(f'${name}' for name in values)}"
        except ValueError as error:
            problem = f"write $$ for a dollar sign ({error})"
        raise ConceptError(f"{self.id}/prompts/{step}.md: {problem}")


def load_concept(folder: Path) -> Concept:
    if not re.fullmatch(r"[a-z][a-z0-9_]*", folder.name):
        raise ConceptError(f"{folder.name}: use only small letters, digits and _ in folder names")
    settings = _Settings(folder / "concept.toml")
    length = settings.section("length")
    size = settings.section("format")
    concept = Concept(
        id=folder.name,
        folder=folder,
        name=settings.text("name"),
        summary=settings.text("summary"),
        look=settings.text("look"),
        steps=_steps(settings),
        shortest=length.number("shortest"),
        longest=length.number("longest"),
        width=size.number("width"),
        height=size.number("height"),
        scoring=_scoring(folder / "scoring.toml"),
    )
    for part in (length, size, settings):
        part.refuse_unknown()
    if not concept.shortest <= concept.longest <= LONGEST_SHORT:
        length.fail(f"shortest must not pass longest, and longest must not pass {LONGEST_SHORT}")
    if concept.width >= concept.height:
        size.fail("a Short is taller than it is wide")
    if concept.width % 2 or concept.height % 2:
        size.fail("width and height must be even numbers, or the video cannot be encoded")
    for step, names in PROMPTS.items():
        if step in concept.steps:
            concept.prompt(step, **dict.fromkeys(names, ""))  # finds mistakes early
    return concept


def load_concepts(folder: Path) -> tuple[dict[str, Concept], list[str]]:
    """Reads every concept, and returns the problems of those that cannot be used.

    A mistake in one concept does not stop the others.
    """
    concepts, problems = {}, []
    if not folder.is_dir():
        return {}, [f"The folder {folder} does not exist"]
    for item in sorted(folder.iterdir()):
        if item.is_dir() and not item.name.startswith((".", "__")):
            try:
                concepts[item.name] = load_concept(item)
            except ConceptError as error:
                problems.append(str(error))
    return concepts, problems


def _steps(settings: _Settings) -> tuple[str, ...]:
    steps = settings.take("steps", list, "a list of steps")
    if not all(isinstance(step, str) for step in steps):
        settings.fail("steps must be a list of names in quotes")
    try:
        check_steps(steps)
    except ValueError as error:
        settings.fail(str(error))
    missing = [step for step in REQUIRED_STEPS if step not in steps]
    if missing:
        settings.fail(f"these steps are required: {', '.join(missing)}")
    if "voice" in steps and "script" not in steps:
        settings.fail("the voice step needs the script step")
    return tuple(steps)


def _scoring(path: Path) -> tuple[Criterion, ...]:
    settings = _Settings(path)
    criteria = []
    for name in list(settings.values):
        part = settings.section(name)
        criteria.append(Criterion(name, part.text("question"), part.number("weight")))
        part.refuse_unknown()
    if not criteria:
        settings.fail("add at least one question")
    return tuple(criteria)


class _Settings:
    """Takes values from a file one by one, and checks each of them."""

    def __init__(self, path: Path, values: Mapping[str, Any] | None = None, section: str = ""):
        self.path = path
        self.where = section
        self.values = dict(self._read() if values is None else values)

    def _read(self) -> dict[str, Any]:
        try:
            with self.path.open("rb") as file:
                return tomllib.load(file)
        except FileNotFoundError:
            self.fail("this file is missing")
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
            self.fail(f"this file cannot be read: {error}")

    def fail(self, problem: str) -> NoReturn:
        section = f" [{self.where}]" if self.where else ""
        raise ConceptError(f"{self.path.parent.name}/{self.path.name}{section}: {problem}")

    def take(self, name: str, kind: type, wanted: str) -> Any:
        if name not in self.values:
            self.fail(f"{name} is missing")
        value = self.values.pop(name)
        if type(value) is not kind:
            self.fail(f"{name} must be {wanted}")
        return value

    def text(self, name: str) -> str:
        value = self.take(name, str, "text in quotes").strip()
        if not value:
            self.fail(f"{name} is empty")
        return value

    def number(self, name: str) -> int:
        value = self.take(name, int, "a whole number")
        if value < 1:
            self.fail(f"{name} must be at least 1")
        return value

    def section(self, name: str) -> _Settings:
        return _Settings(self.path, self.take(name, dict, f"a section, [{name}]"), name)

    def refuse_unknown(self) -> None:
        """Finds spelling mistakes, which would otherwise be ignored in silence."""
        if self.values:
            self.fail(f"unknown setting: {', '.join(self.values)}")
