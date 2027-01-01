"""Which skill does what in each step, and what it delivered.

`TASKS` is the plan, shown before the work starts. During a step, each task writes in the
attempt's folder when it starts and what it delivers, so the page shows it at once. A failed or
interrupted attempt keeps its log too.
"""

import json
import logging
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from shorts_studio import chat, usage
from shorts_studio.concepts import Concept
from shorts_studio.modules import Paused, PlanLimit
from shorts_studio.worker import Job

log = logging.getLogger(__name__)

FILE = "skills.json"
LONGEST = 600  # characters of a delivery

STORY = "screenwriting-storytelling"
MOTION = "motion-video-design"
DIRECTOR = "art-director"
UNIVERSE = "universe-architect"
VOICES = "ttsforfree"
RULES = "style_rules"  # a task that is only needed once for each saved style
MUSIC = "music"
LOOKS = "looks"  # the step of the tasks that belong to no video
REMOTION = ("remotion-markup", "remotion-captions")
# What the 3D artist must open before it writes code. It chooses the other Blender skills itself.
FOR_THE_ARTIST = (
    "blender-character-rigging",
    "blender-animation",
    "blender-pbr-materials",
    "blender-camera-framing",
    "blender-asset-qa",
)
# For the simple scenes of the storyboard, which must be quick.
FOR_ROUGH_SCENES = ("blender-core", "blender-camera-framing")
FOR_LOOKS = ("blender-pbr-materials", "blender-compositing", "blender-weather-fx")
FOR_PARTS = ("blender-core", "blender-asset-qa")
# Only if Claude builds the scenes of the concept.
BY_THE_ARTIST = ("rough", "build", "look", "parts")


@dataclass(frozen=True)
class Task:
    step: str
    work: str
    skills: tuple[str, ...]
    universe: bool = True  # it also gets the universe of the concept, if there is one
    light: bool = False  # simple enough for a smaller model, which uses less of the plan

    def skills_for(self, concept: Concept | None) -> tuple[str, ...]:
        has_world = self.universe and concept is not None and concept.universe is not None
        return (*self.skills, UNIVERSE) if has_world else self.skills


TASKS = {
    "concept": Task("concept", "Creates a new series", (STORY,), universe=False),
    RULES: Task(
        "shot_list",
        "Makes the visual rules of the universe say the same as its new style",
        (UNIVERSE,),
        universe=False,
    ),
    "world": Task("universe", "Creates the world of the series", (UNIVERSE,), universe=False),
    "ideas": Task("idea", "Finds the drama in each story", (STORY,)),
    "script": Task("script", "Writes the script", (STORY,)),
    "editor": Task("script", "Reviews the story and asks for changes", (STORY,)),
    "casting": Task("voice", "Chooses a voice for each speaker", (VOICES,), light=True),
    "shots": Task("shot_list", "Plans the pictures, the camera and the cuts", (STORY, MOTION)),
    "plan_review": Task(
        "shot_list",
        "Judges the plan before any 3D work, and asks for changes",
        (DIRECTOR, STORY, MOTION),
    ),
    "rough": Task(
        "storyboard",
        "Builds simple versions of the places, clothes and things of the story",
        FOR_ROUGH_SCENES,
    ),
    "storyboard_look": Task(
        "storyboard",
        "Looks at the quick pictures and finds what does not work",
        (DIRECTOR, STORY, MOTION),
    ),
    "storyboard_fix": Task(
        "storyboard", "Corrects the shots, then they are drawn again", (STORY, MOTION)
    ),
    "graphics": Task("texts", "Chooses small graphics that checked facts prove", (MOTION,)),
    "trial": Task("texts", "May try one other setting of the look of the series", (MOTION,)),
    "texts": Task("texts", "Designs the texts on the screen", (*REMOTION, MOTION)),
    "texts_look": Task(
        "texts", "Looks at the texts over the storyboard and asks for fixes", (DIRECTOR, MOTION)
    ),
    "soundtrack": Task(
        "soundtrack",
        "Chooses the music, where it grows, and the sound effects",
        (MUSIC,),
        light=True,
    ),
    "compose": Task(
        "soundtrack",
        "Composes the music by itself, if the AI model cannot make it",
        (MUSIC,),
        universe=False,
    ),
    "build": Task(
        "preview",
        "Builds the people, their movements, the places and the light",
        (MOTION, *FOR_THE_ARTIST),
    ),
    "look": Task("preview", "Looks at the pictures and asks for fixes", (DIRECTOR, MOTION)),
    "details": Task("details", "Writes the title and the description", (STORY,), universe=False),
    "parts": Task(
        "final_approval",
        "Keeps 3D parts for later videos of the same country and time",
        FOR_PARTS,
        universe=False,
    ),
    # Not part of a video: the owner asks for another look on the Universes page.
    "look_examples": Task(LOOKS, "Describes the examples of the owner", (DIRECTOR,), False),
    "look_web": Task(LOOKS, "Searches the web for ideas", (DIRECTOR,), False),
    "look_web_pictures": Task(LOOKS, "Looks at what was found", (DIRECTOR,), False, light=True),
    "look_ideas": Task(LOOKS, "Thinks of three directions", (DIRECTOR,)),
    "look_build": Task(LOOKS, "Makes pictures of a real video in a new look", FOR_LOOKS),
    "look_ways": Task(LOOKS, "Thinks of three ways to move", (MOTION,)),
    "look_ranking": Task(
        LOOKS, "Compares the looks without knowing which is which", (DIRECTOR,), universe=False
    ),
}


@dataclass
class Delivery:
    """What a task says about its work while it goes on."""

    _save: Callable[[], None]
    text: str = ""
    opened: list[str] = field(default_factory=list)  # skills that Claude opened by itself

    def says(self, text: str) -> None:
        self.text = " ".join(text.split())[:LONGEST]

    def opens(self, skill: str) -> None:
        if skill not in self.opened:
            self.opened.append(skill)
            self._save()


@contextmanager
def at_work(job: Job, name: str, concept: Concept | None) -> Iterator[Delivery]:
    """Shows a task on the page while the block runs, then what it delivered."""
    entries = read(job.folder)
    entry: dict[str, Any] = {
        "task": name,
        "skills": list(TASKS[name].skills_for(concept)),
        "state": "working",
        "started": _now(),
    }
    entries.append(entry)

    def save() -> None:
        entry.update(delivered=delivery.text, opened=list(delivery.opened))
        if total := usage.add_up(used):
            entry["usage"] = total
        _write(job.folder, entries)

    used: list[usage.Usage] = []
    delivery = Delivery(save)
    save()
    try:
        with chat.about(TASKS[name].work), usage.light(TASKS[name].light):
            with usage.about(name), usage.collect() as used:
                yield delivery
    except BaseException as error:
        entry["state"] = "waiting" if isinstance(error, Paused | PlanLimit) else "stopped"
        delivery.says(delivery.text or str(error) or type(error).__name__)
        raise
    else:
        entry["state"] = "delivered"
    finally:
        entry["ended"] = _now()
        save()


def reuse(job: Job, name: str, concept: Concept, text: str) -> None:
    """Work of an earlier try that is used again."""
    with at_work(job, name, concept) as delivery:
        delivery.says(f"Made in an earlier try, and used again. {text}")


def read(folder: Path) -> list[dict[str, Any]]:
    """The log of one attempt. Empty if no skill worked, or if an older version made it."""
    try:
        found = json.loads((folder / FILE).read_text(encoding="utf-8"))
    except OSError, ValueError:
        return []
    known = isinstance(found, list) and all(isinstance(entry, dict) for entry in found)
    return [entry for entry in found if entry.get("task") in TASKS] if known else []


def planned(steps: Sequence[str], concept: Concept | None) -> list[tuple[str, Task]]:
    """The tasks of a video, in the order of the work."""
    builds = concept is None or concept.claude_builds
    world, style = (concept.universe, concept.saved_style) if concept else (None, None)
    changes_rules = bool(world and style and world.rules_for != style.version)
    return [
        (name, task)
        for name, task in TASKS.items()
        if task.step in steps
        and (name not in BY_THE_ARTIST or builds)
        and (name != RULES or changes_rules)
    ]


def _write(folder: Path, entries: list[dict[str, Any]]) -> None:
    """Never stops a step: this is only information for the owner."""
    new = folder / f"{FILE}.new"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        new.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
    except OSError as error:
        log.warning("The work of the skills could not be noted: %s", error)
        return
    for _ in range(10):
        try:
            new.replace(folder / FILE)
            return
        except OSError:
            time.sleep(0.05)  # Windows refuses while the page reads the file
    log.warning("The work of the skills could not be noted")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
