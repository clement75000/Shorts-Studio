"""What a concept can show: its places, models and lights, from `kit.toml`.

The shot list uses only these names, and the 3D engine builds each of them.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from shorts_studio.settings import Settings


@dataclass(frozen=True)
class Place:
    description: str
    spots: Mapping[str, str]  # marked positions, with what they are


@dataclass(frozen=True)
class Model:
    description: str
    actions: Mapping[str, str]
    only_at: tuple[str, ...]  # spots; empty if it can be anywhere
    credits: Mapping[str, str]  # by style: what every video that shows it must say


@dataclass(frozen=True)
class Kit:
    lights: Mapping[str, str]
    places: Mapping[str, Place]
    models: Mapping[str, Model]


def load_kit(path: Path) -> Kit:
    settings = Settings(path)
    lights = _names(settings.section("lights"))
    places, models = {}, {}
    for name, part in _parts(settings.section("places")):
        places[name] = Place(part.text("description"), _names(part.section("spots")))
        part.refuse_unknown()
    spots = {spot for place in places.values() for spot in place.spots}
    for name, part in _parts(settings.section("models")):
        only_at = part.take("only_at", list, "a list of spots") if "only_at" in part.values else []
        for spot in only_at:
            if spot not in spots:
                part.fail(f"only_at names a spot that no place has: {spot}")
        actions = _names(part.section("actions"))
        credits = _names(part.section("credits")) if "credits" in part.values else {}
        models[name] = Model(part.text("description"), actions, tuple(only_at), credits)
        part.refuse_unknown()
    settings.refuse_unknown()
    return Kit(lights, places, models)


def _parts(section: Settings) -> list[tuple[str, Settings]]:
    _check_names(section)
    return [(name, section.section(name)) for name in list(section.values)]


def _names(section: Settings) -> dict[str, str]:
    _check_names(section)
    return {name: section.text(name) for name in list(section.values)}


def _check_names(section: Settings) -> None:
    if not section.values:
        section.fail("add at least one")
    for name in section.values:
        if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
            section.fail(f"{name}: use only small letters, digits and _ in names")
