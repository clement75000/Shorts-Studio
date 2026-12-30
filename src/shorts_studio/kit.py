"""What a concept can show: its places, models and lights, from `kit.toml`.

Almost every concept starts from the neutral kit in `kits/neutral`, which shows no time and no
country: Claude builds the real places and things of each story on top of it.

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
    too_close: tuple[tuple[str, str], ...] = ()  # pairs where two people would touch


@dataclass(frozen=True)
class Model:
    description: str
    actions: Mapping[str, str]
    only_at: tuple[str, ...]  # spots; empty if it can be anywhere
    credits: Mapping[str, str]  # by style: what every video that shows it must say
    person: bool = False


@dataclass(frozen=True)
class Kit:
    lights: Mapping[str, str]
    places: Mapping[str, Place]
    models: Mapping[str, Model]
    folder: Path  # with the code that builds them
    neutral: bool = False  # the shot list must say what each place really is


def load_kit(path: Path, folder: Path) -> Kit:
    settings = Settings(path)
    neutral = "neutral" in settings.values and settings.take("neutral", bool, "true or false")
    lights = _names(settings.section("lights"))
    places, models = {}, {}
    for name, part in _parts(settings.section("places")):
        named = _names(part.section("spots"))
        places[name] = Place(part.text("description"), named, _too_close(part, named))
        part.refuse_unknown()
    spots = {spot for place in places.values() for spot in place.spots}
    for name, part in _parts(settings.section("models")):
        only_at = part.take("only_at", list, "a list of spots") if "only_at" in part.values else []
        for spot in only_at:
            if spot not in spots:
                part.fail(f"only_at names a spot that no place has: {spot}")
        actions = _names(part.section("actions"))
        credits = _names(part.section("credits")) if "credits" in part.values else {}
        person = "person" in part.values and part.take("person", bool, "true or false")
        models[name] = Model(part.text("description"), actions, tuple(only_at), credits, person)
        part.refuse_unknown()
    settings.refuse_unknown()
    return Kit(lights, places, models, folder, neutral)


def _too_close(part: Settings, spots: Mapping[str, str]) -> tuple[tuple[str, str], ...]:
    if "too_close" not in part.values:
        return ()
    pairs = part.take("too_close", list, "a list of pairs of spots")
    for pair in pairs:
        if not isinstance(pair, list) or len(pair) != 2 or not all(s in spots for s in pair):
            part.fail(f"too_close needs pairs of spots of this place, not {pair}")
    return tuple((one, two) for one, two in pairs)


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
