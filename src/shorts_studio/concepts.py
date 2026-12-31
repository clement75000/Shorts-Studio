"""Reads concepts from their folders, and explains mistakes in plain words.

A concept is a folder of settings. Adding one never needs a change to the pipeline.
"""

import re
import string
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from shorts_studio import styles
from shorts_studio.kit import Kit, load_kit
from shorts_studio.paths import KITS
from shorts_studio.settings import ConceptError, Settings
from shorts_studio.steps import CONCEPT, check_steps
from shorts_studio.universe import LOOK, OTHER_STYLE, Look, Universe, load_universe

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
    "shot_list": ("title", "end_point", "look"),
    "details": ("title",),
}
GRAPHICS = ("date", "timeline", "size", "map")  # from checked facts, over the pictures
STYLES = styles.PEOPLE  # how the people look; each has its own file in the kit
STYLE_VERSION = "style_version"  # in a shot list; left out without a saved style
LONGEST_SHORT = 180  # seconds; YouTube treats longer videos as normal ones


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
    style: str  # one of STYLES
    art_direction: str  # the style guide of this look; empty if the concept has none
    universe: Universe | None  # the world of all its videos
    claude_builds: bool  # Claude writes and runs Blender code for the scenes, unrestricted
    countdown: int | None  # seconds shown on the screen, down to zero
    for_children: bool  # YouTube asks it for every video
    dialogue: bool  # characters may speak, not only the narrator
    graphics: tuple[str, ...]  # those of GRAPHICS that Claude may choose
    steps: tuple[str, ...]
    shortest: int  # seconds
    longest: int
    width: int  # pixels
    height: int
    scoring: tuple[Criterion, ...]
    kit: Kit
    saved_style: styles.Style | None = None  # of the universe; it gives the three texts above
    first_look: Look | None = None  # what they were without a saved style

    @property
    def style_id(self) -> str:
        """Names the exact look, so that 3D parts of one style never end up in another."""
        return self.saved_style.id if self.saved_style else self.style

    @property
    def lifelike(self) -> bool:
        """Whether a viewer could take the pictures for real ones."""
        return self.saved_style.lifelike if self.saved_style else self.style == "realistic"

    @property
    def real_events(self) -> bool:
        """Whether its stories really happened. The others are invented, and state no fact."""
        return "fact_check" in self.steps

    @property
    def style_guide(self) -> str:
        """The look and its style guide, for the prompts about pictures."""
        guide = f"\nTHE STYLE GUIDE\n{self.art_direction}\n" if self.art_direction else ""
        return f"THE LOOK\n{self.look}\n{guide}"

    @property
    def styles(self) -> list[str]:
        """The styles that its 3D kit can show."""
        return [name for name in STYLES if (self.kit.folder / f"{name}.py").is_file()]

    def with_look(self, look: Look) -> Concept:
        return replace(self, style=look.style, look=look.look, art_direction=look.guide)

    def with_style(self, saved: styles.Style | None) -> Concept:
        """The concept in a saved style of its universe. None gives its look without any."""
        first = self.first_look or Look(self.style, self.look, self.art_direction)
        if saved is None:
            return replace(self.with_look(first), saved_style=None, first_look=None)
        if saved.people not in self.styles:
            raise ConceptError(
                f"The saved style {saved.name} needs {saved.people} people, and the 3D kit of"
                f" {self.id} has none"
            )
        look = Look(saved.people, saved.look, saved.guide)
        return replace(self.with_look(look), saved_style=saved, first_look=first)

    def for_plan(self, plan: Mapping[str, Any]) -> Concept:
        """The concept in the style that a shot list was made with, whatever is saved since."""
        version = plan.get(STYLE_VERSION)
        if version == (self.saved_style.version if self.saved_style else None):
            return self
        if version is None:
            return self.with_style(None)
        if self.universe is None:
            raise ConceptError(f"The universe of {self.id} is missing, and its videos need it")
        return self.with_style(styles.load(self.universe.folder, version))

    @property
    def style_mark(self) -> dict[str, int]:
        """What a shot list notes, for `for_plan`."""
        return {STYLE_VERSION: self.saved_style.version} if self.saved_style else {}

    def world(self, work: str) -> str:
        """What the universe says about a kind of work, for a prompt. Empty without a universe."""
        if self.universe is None:
            return ""
        text = self.universe.text(work, real_events=self.real_events)
        written_for = self.universe.rules_for
        mine = self.saved_style.version if self.saved_style else None
        # An earlier video keeps its style, but the universe has only one set of rules.
        return f"{text}{OTHER_STYLE}" if written_for and written_for != mine else text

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


def load_concept(folder: Path, universes: Path) -> Concept:
    if not re.fullmatch(r"[a-z][a-z0-9_]*", folder.name):
        raise ConceptError(f"{folder.name}: use only small letters, digits and _ in folder names")
    settings = Settings(folder / "concept.toml")
    length = settings.section("length")
    size = settings.section("format")
    style = settings.text("style")
    concept = Concept(
        id=folder.name,
        folder=folder,
        name=settings.text("name"),
        summary=settings.text("summary"),
        look=settings.text("look"),
        style=style,
        art_direction=_art_direction(folder, style),
        universe=_universe(settings, folder, universes),
        claude_builds="claude_builds" in settings.values
        and settings.take("claude_builds", bool, "true or false"),
        countdown=settings.number("countdown") if "countdown" in settings.values else None,
        for_children="for_children" in settings.values
        and settings.take("for_children", bool, "true or false"),
        dialogue="dialogue" in settings.values and settings.take("dialogue", bool, "true or false"),
        graphics=_graphics(settings),
        steps=_steps(settings),
        shortest=length.number("shortest"),
        longest=length.number("longest"),
        width=size.number("width"),
        height=size.number("height"),
        scoring=_scoring(folder / "scoring.toml"),
        kit=_kit(folder),
    )
    for part in (length, size, settings):
        part.refuse_unknown()
    if concept.style not in STYLES:
        settings.fail(f"style must be one of: {', '.join(STYLES)}")
    if not concept.shortest <= concept.longest <= LONGEST_SHORT:
        length.fail(f"shortest must not pass longest, and longest must not pass {LONGEST_SHORT}")
    for name, model in concept.kit.models.items():
        for style in model.credits:
            if style not in STYLES:
                settings.fail(f"kit.toml: the credits of {name} name an unknown style: {style}")
    if concept.dialogue and "voice" not in concept.steps:
        settings.fail("dialogue needs the voice step")
    for step in ("texts", "soundtrack"):
        if step in concept.steps and "voice" not in concept.steps:
            settings.fail(f"the {step} step needs the voice step")
    if concept.graphics and not {"texts", "fact_check"} <= set(concept.steps):
        settings.fail("graphics need the texts and fact_check steps: they show checked facts")
    if concept.width >= concept.height:
        size.fail("a Short is taller than it is wide")
    if concept.width % 2 or concept.height % 2:
        size.fail("width and height must be even numbers, or the video cannot be encoded")
    for step, names in PROMPTS.items():
        if step in concept.steps:
            concept.prompt(step, **dict.fromkeys(names, ""))  # finds mistakes early
    if concept.universe and (look := concept.universe.look):
        if look.style not in concept.styles:
            raise ConceptError(
                f"universes/{concept.universe.id}/{LOOK}: the 3D kit of {concept.id} has no"
                f" {look.style} style"
            )
        concept = concept.with_look(look)
    if concept.universe and (saved := styles.load(concept.universe.folder)):
        concept = concept.with_style(saved)
    return concept


def load_concepts(folder: Path, universes: Path) -> tuple[dict[str, Concept], list[str]]:
    """Reads every concept, and returns the problems of those that cannot be used.

    A mistake in one concept does not stop the others.
    """
    concepts, problems = {}, []
    if not folder.is_dir():
        return {}, [f"The folder {folder} does not exist"]
    for item in sorted(folder.iterdir()):
        if item.is_dir() and not item.name.startswith((".", "__")):
            try:
                concepts[item.name] = load_concept(item, universes)
            except ConceptError as error:
                problems.append(str(error))
    return concepts, problems


def _kit(folder: Path) -> Kit:
    """The concept's own kit if it has one, as for a game with marbles, or else the neutral one."""
    if (folder / "kit.toml").is_file():
        return load_kit(folder / "kit.toml", folder / "kit")
    return load_kit(KITS / "neutral" / "kit.toml", KITS / "neutral")


def _steps(settings: Settings) -> tuple[str, ...]:
    steps = settings.take("steps", list, "a list of steps")
    if not all(isinstance(step, str) for step in steps):
        settings.fail("steps must be a list of names in quotes")
    try:
        check_steps(steps)
    except ValueError as error:
        settings.fail(str(error))
    if CONCEPT in steps:
        settings.fail(f"the step {CONCEPT} only creates new concepts, so leave it out")
    missing = [step for step in REQUIRED_STEPS if step not in steps]
    if missing:
        settings.fail(f"these steps are required: {', '.join(missing)}")
    if "voice" in steps and "script" not in steps:
        settings.fail("the voice step needs the script step")
    return tuple(steps)


def _graphics(settings: Settings) -> tuple[str, ...]:
    if "graphics" not in settings.values:
        return ()
    kinds = settings.take("graphics", list, "a list of names in quotes")
    if not all(kind in GRAPHICS for kind in kinds):
        settings.fail(f"graphics may only name: {', '.join(GRAPHICS)}")
    return tuple(dict.fromkeys(kinds))


def universe_id(concept: str) -> str:
    """The folder of a concept's own universe. The skill allows dashes, and no underscores."""
    return concept.replace("_", "-")


def _universe(settings: Settings, settings_folder: Path, universes: Path) -> Universe | None:
    if "universe" not in settings.values:
        usual = universes / universe_id(settings_folder.name)
        return load_universe(usual) if usual.is_dir() else None
    name = settings.text("universe")
    if not re.fullmatch(r"[a-z][a-z0-9_-]*", name):
        settings.fail("universe must be the name of a folder in universes")
    if not (universes / name).is_dir():
        settings.fail(f"the universe {name} does not exist")
    return load_universe(universes / name)


def _art_direction(folder: Path, style: str) -> str:
    if style not in STYLES:  # explained later, with the other settings
        return ""
    path = folder / "art_direction" / f"{style}.md"
    if not path.is_file():
        return ""
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        raise ConceptError(f"{folder.name}/art_direction/{style}.md: this file is empty")
    return text


def _scoring(path: Path) -> tuple[Criterion, ...]:
    settings = Settings(path)
    criteria = []
    for name in list(settings.values):
        part = settings.section(name)
        criteria.append(Criterion(name, part.text("question"), part.number("weight")))
        part.refuse_unknown()
    if not criteria:
        settings.fail("add at least one question")
    return tuple(criteria)
