"""A concept that names a universe, and what each step gets from it."""

import json
from pathlib import Path

import pytest
from library import CONCEPTS, NO_UNIVERSES, UNIVERSES

from shorts_studio.concepts import load_concept
from shorts_studio.settings import ConceptError
from shorts_studio.universe import (
    CAMERA,
    FORMAT,
    PACKAGES,
    PICTURES,
    SOUND,
    WRITING,
    describe,
    load_universe,
)


def write_universe(folder: Path, **about) -> Path:
    (folder / "contexts").mkdir(parents=True)
    canon = {"name": "Harbor", "version": "1.0.0"}
    (folder / "universe.json").write_text(json.dumps(canon), encoding="utf-8")
    known = {"id": folder.name, "version": "1.0.0", "released": True, "digest": "a"} | about
    for work in PACKAGES:
        package = {"format": FORMAT, "client": work, "universe": known, "rule": f"Rule: {work} é"}
        change(folder, work, package)
    return folder


def change(folder: Path, work: str, package) -> None:
    path = folder / "contexts" / f"series-{work}.json"
    path.write_text(json.dumps(package), encoding="utf-8")


def make_concept(tmp_path: Path, source: Path, universe: str = '"harbor"') -> Path:
    (tmp_path / "concepts").mkdir()
    folder = source.copy(tmp_path / "concepts" / source.name)
    settings = folder / "concept.toml"
    text = settings.read_text(encoding="utf-8")
    settings.write_text(f"universe = {universe}\n{text}", encoding="utf-8")
    return folder


MARBLES = Path(__file__).parent / "concepts" / "marble_race"
ROME = CONCEPTS / "last_60_seconds"


def test_a_concept_can_name_a_universe(tmp_path: Path) -> None:
    write_universe(tmp_path / "universes" / "harbor")
    concept = load_concept(make_concept(tmp_path, MARBLES), tmp_path / "universes")
    assert (concept.universe.name, concept.universe.version) == ("Harbor", "1.0.0")
    for work in (WRITING, CAMERA, PICTURES):
        text = concept.world(work)
        assert "THE UNIVERSE: Harbor" in text
        assert f"Rule: {work} é" in text
        assert "real events" not in text


@pytest.mark.parametrize(
    ("look", "said"),
    [
        ({"style": "stylized", "look": "x"}, "must have a style"),
        ({"style": "stylized", "look": "x", "guide": " "}, "must have a style"),
        ({"style": "watercolor", "look": "x", "guide": "y"}, "has no watercolor style"),
    ],
)
def test_a_wrong_look_is_explained(tmp_path: Path, look, said) -> None:
    folder = tmp_path / "universes" / "harbor"
    write_universe(folder)
    (folder / "look.json").write_text(json.dumps(look), encoding="utf-8")
    with pytest.raises(ConceptError, match=said):
        load_concept(make_concept(tmp_path, ROME), tmp_path / "universes")


def test_a_universe_never_adds_to_real_history(tmp_path: Path) -> None:
    write_universe(tmp_path / "universes" / "harbor")
    concept = load_concept(make_concept(tmp_path, ROME), tmp_path / "universes")
    assert "It is not\na source" in concept.world(WRITING)


def test_a_concept_without_a_universe_is_unchanged() -> None:
    assert load_concept(ROME, NO_UNIVERSES).universe is None
    assert load_concept(ROME, NO_UNIVERSES).world(WRITING) == ""


@pytest.mark.parametrize(
    ("universe", "problem"),
    [('"gone"', "gone does not exist"), ('"../x"', "name of a folder"), ("3", "text in quotes")],
)
def test_a_wrong_name_is_explained(tmp_path: Path, universe: str, problem: str) -> None:
    folder = make_concept(tmp_path, MARBLES, universe)
    with pytest.raises(ConceptError, match=problem):
        load_concept(folder, tmp_path / "universes")


@pytest.mark.parametrize(
    ("about", "problem"),
    [
        ({"released": False}, "draft"),
        ({"version": "0.9.0"}, "out of date"),
        ({"id": "other"}, "another universe"),
    ],
)
def test_only_an_approved_and_current_universe_is_used(tmp_path, about, problem) -> None:
    with pytest.raises(ConceptError, match=problem):
        load_universe(write_universe(tmp_path / "harbor", **about))


def test_broken_packages_are_explained(tmp_path: Path) -> None:
    folder = write_universe(tmp_path / "harbor")
    package = json.loads((folder / "contexts" / "series-video.json").read_text(encoding="utf-8"))
    mixed = package | {"universe": package["universe"] | {"digest": "b"}}
    for broken, problem in (
        (mixed, "different versions"),
        (package | {"format": "universe-context/2"}, "not a package"),
        ([], "cannot be read"),
    ):
        change(folder, "video", broken)
        with pytest.raises(ConceptError, match=problem):
            load_universe(folder)
    (folder / "contexts" / "series-video.json").unlink()
    with pytest.raises(ConceptError, match="series-video.json: this file is missing"):
        load_universe(folder)


def test_a_universe_is_described_even_with_parts_that_it_does_not_use(tmp_path: Path) -> None:
    folder = write_universe(tmp_path / "harbor")
    assert describe(folder)["cast"] == {}
    unused = {"applies": False, "reason": "Not needed"}
    canon = {"name": "Harbor", "version": "1.0.0", "visual": {"color": unused}, "variables": unused}
    (folder / "universe.json").write_text(json.dumps(canon), encoding="utf-8")
    (folder / "characters").mkdir()
    gull = {"id": "gull", "name": "Gull", "canonical": "A round bird"}
    (folder / "characters" / "gull.json").write_text(json.dumps(gull), encoding="utf-8")
    world = describe(folder)
    assert (world["palette"], world["free"]) == ([], [])
    assert world["cast"] == {"Characters": [{"name": "Gull", "what": "A round bird"}]}


def test_the_sound_gets_every_rule_but_not_the_pictures() -> None:
    world = load_universe(UNIVERSES / "tiny-stories")
    whole, short = json.loads(world.packages[PICTURES]), json.loads(world.packages[SOUND])
    for part in ("anchors", "forbidden"):
        for id, one in whole["global"][part].items():
            assert short[part][id]["rule"] == one["rule"]
    assert short["sound"] == whole["global"]["rules"]["sound"]
    dib = short["characters"]["dib"]
    assert dib["voice"] and dib["personality"] and len(dib["forbidden"]) == 3
    assert len(world.packages[SOUND]) < len(world.packages[PICTURES]) / 2


def test_an_unknown_package_is_given_whole_for_the_sound(tmp_path: Path) -> None:
    world = load_universe(write_universe(tmp_path / "harbor"))
    assert world.packages[SOUND] == world.packages[PICTURES]
