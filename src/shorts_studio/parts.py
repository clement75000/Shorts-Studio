"""3D parts of approved videos, kept for later stories of the same country and time.

A universe holds them in `parts/<id>`: the Blender code, a picture and a label with a country, a
town and years. The code compares this label with the setting of a story. A part that does not
match is never named to Claude, so a story in London cannot get the clothes of another time.
`part_work.py` makes them.
"""

import json
import logging
import re
import shutil
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from shorts_studio.concepts import Concept
from shorts_studio.worker import Job

log = logging.getLogger(__name__)

FOLDER = "parts"
LABEL, SOURCE, PICTURE = "part.json", "part.py", "picture.png"
LONGEST_SPAN = 100  # years; a part for "always" would end up in the wrong story


# --- The label --------------------------------------------------------------------------------


def setting_problems(setting: Mapping[str, Any] | None) -> list[str]:
    """What is wrong with the place and the time of a story."""
    if setting is None:
        return ['"setting" is missing.']
    first, last = setting["first_year"], setting["last_year"]
    problems = []
    if not re.fullmatch(r"([A-Z]{2})?", setting["country"]):
        problems.append('The country of "setting" must be two capital letters, or empty.')
    if setting["town"] and not setting["country"]:
        problems.append('"setting" has a town, so it must have a country.')
    if not first <= last or last - first > LONGEST_SPAN:
        problems.append(
            'The years of "setting" must go from the first to the last, over at most'
            f" {LONGEST_SPAN} years."
        )
    return problems


def matches(part: Mapping[str, Any], setting: Mapping[str, Any]) -> bool:
    """Whether a part belongs to the place and the time of a story."""
    same_town = part["town"].casefold() in ("", setting["town"].casefold())
    return (
        bool(setting["country"])
        and part["country"] == setting["country"]
        and same_town
        and part["first_year"] <= setting["first_year"]
        and setting["last_year"] <= part["last_year"]
    )


def where_and_when(label: Mapping[str, Any]) -> str:
    """Such as "London, GB, 1923"."""
    years = [_year(label["first_year"])]
    if label["last_year"] != label["first_year"]:
        years.append(_year(label["last_year"]))
    place = [label["town"], label["country"]] if label["country"] else ["No country"]
    return ", ".join([*filter(None, place), " to ".join(years)])


def _year(year: int) -> str:
    return f"{-year} BC" if year < 0 else str(year)


# --- Parts for a story ------------------------------------------------------------------------


def for_prompt(job: Job, concept: Concept, code: str) -> str:
    """The parts that belong to this story, for the one who builds its scenes. Often empty."""
    found = find(concept, job.results["shot_list"].get("setting"), job.project.id)
    if not found:
        return ""
    listed = [
        f"- {folder / SOURCE} ({label['kind']}; {where_and_when(label)}): {label['what']}"
        for folder, label in found
    ]
    return "\n".join(
        [
            "PARTS OF EARLIER VIDEOS",
            "The owner approved these, and they belong to the country and the time of this story."
            f" Where one fits, copy its code into `{code}` and go on from it. Never import it,"
            f" because the app copies only `{code}`. Each has `build()`, or `build(person)` for"
            f" clothes, and a {PICTURE} beside it. The facts and the plan win over them, and two"
            " videos must not look the same.",
            *listed,
            "",
        ]
    )


def find(
    concept: Concept, setting: Mapping[str, Any] | None, video: int | None = None
) -> list[tuple[Path, dict[str, Any]]]:
    """The parts for a setting, except those that this video gave itself."""
    if concept.universe is None or not setting:
        return []
    found = []
    for path in sorted((concept.universe.folder / FOLDER).glob(f"[a-z]*/{LABEL}")):
        try:
            label = json.loads(path.read_text(encoding="utf-8"))
            fits = matches(label, setting) and label["style"] == concept.style_id
            if fits and label["video"] != video and (path.parent / SOURCE).is_file():
                found.append((path.parent, label))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            log.warning("The part %s cannot be read: %s", path.parent.name, error)
    return found


# --- After the approval -------------------------------------------------------------------------


def install(kept: Mapping[str, Any] | None, concept: Concept | None) -> None:
    """Copies the parts of an approved video to the universe. An existing one is never replaced."""
    if not kept or concept is None or concept.universe is None:
        return
    parts = concept.universe.folder / FOLDER
    for part in kept["parts"]:
        source, target = Path(part["folder"]), parts / part["id"]
        if target.exists() or not source.is_dir():
            continue
        parts.mkdir(exist_ok=True)
        # Somewhere else first, so that a cut copy is never used.
        waiting = Path(tempfile.mkdtemp(prefix=".new-", dir=parts))
        try:
            shutil.copytree(source, waiting / target.name)
            (waiting / target.name).replace(target)
        finally:
            shutil.rmtree(waiting, ignore_errors=True)
