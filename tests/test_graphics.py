"""The small graphics: only what a checked fact says, with lengths that the app computes."""

import json
from pathlib import Path

import pytest
from library import CONCEPTS, NO_UNIVERSES

from shorts_studio import graphics, world_map
from shorts_studio.concepts import GRAPHICS, load_concept
from shorts_studio.settings import ConceptError
from shorts_studio.world_map import MapError

LINES = [
    {"id": "line-1", "text": "One", "start": 0.0, "end": 2.0},
    {"id": "line-2", "text": "Two", "start": 3.0, "end": 9.0},
]
TEXTS = {"frames": 240, "extras": []}
FACTS = {
    1: {"text": "The ship struck an iceberg at 11:40 pm on 14 April 1912"},
    2: {"text": "The ship sank at 2:20 am"},
    3: {"text": "The ship was 269 metres long"},
    4: {"text": "The bridge is 1,250 feet long"},
    5: {"text": "The general was killed on 15 March 44 BC in Rome"},
    6: {"text": "The emperor was killed in AD 41"},
    7: {"text": "1.5 million people came"},
}


def one(kind: str, *items: tuple[str, str, int], line: str = "line-1", **place) -> dict:
    found = [{"name": name, "figure": figure, "fact": fact} for name, figure, fact in items]
    where = {"country": "", "latitude": 0, "longitude": 0} | place
    return {"kind": kind, "line": line, "items": found, "why": "It is clear."} | where


def made(*chosen: dict, texts=TEXTS, kinds=GRAPHICS) -> tuple[list[dict], str]:
    found, problems = graphics.check({"graphics": list(chosen)}, LINES, texts, FACTS, kinds)
    return found, " ".join(problems)


def test_a_date_is_copied_from_its_fact() -> None:
    [date], problems = made(one("date", ("", "14 April 1912", 1), line="line-2"))
    assert not problems
    assert (date["from"], date["to"], date["text"]) == (72, 180, "14 April 1912")


@pytest.mark.parametrize(
    ("graphic", "reason"),
    [
        (one("date", ("", "15 April 1912", 1)), "is not in the words of fact 1"),
        (one("date", ("", "14 April 1912", 9)), "not a confirmed fact"),
        (one("size", ("ship", "269 metres", 3), ("bridge", "250 feet", 4)), "part of a number"),
        (one("size", ("ship", "269 metres", 3), ("people", "1.5 million people", 7)), "same thing"),
        (one("size", ("ship", "269 metres", 3)), "it needs 2 to 3 items"),
        (one("timeline", ("sank", "2:20 am", 2), ("killed", "AD 41", 6)), "one line"),
        (one("timeline", ("killed", "AD 41", 6), ("killed", "44 BC", 5)), "order in time"),
        (one("date", ("The ship struck an iceberg", "1912", 1)), "more than 4 words"),
        (one("date", ("", "14 April 1912", 1), line="line-9"), "line does not exist"),
        (one("poem"), "does not use this kind"),
    ],
)
def test_what_no_fact_proves_is_refused(graphic: dict, reason: str) -> None:
    found, problems = made(graphic)
    assert not found
    assert reason in problems


def test_the_app_computes_the_lengths() -> None:
    [sizes], problems = made(one("size", ("ship", "269 metres", 3), ("bridge", "1,250 feet", 4)))
    assert not problems
    assert [item["part"] for item in sizes["items"]] == [0.706, 1.0]
    assert sizes["text"] == "ship 269 metres bridge 1,250 feet"


def test_years_before_christ_come_first() -> None:
    [line], problems = made(
        one("timeline", ("general", "15 March 44 BC", 5), ("emperor", "AD 41", 6))
    )
    assert not problems
    assert [item["at"] for item in line["items"]] == [0.0, 1.0]


def test_two_texts_never_show_at_once() -> None:
    date = one("date", ("", "14 April 1912", 1))
    assert "another text or graphic" in made(date, date)[1]
    busy = TEXTS | {"extras": [{"from": 10, "to": 30}]}
    assert "another text or graphic" in made(date, texts=busy)[1]
    three = [date] * 3
    assert "at most 2" in made(*three)[1]


def test_only_a_series_about_real_events_may_have_graphics(tmp_path: Path) -> None:
    source = CONCEPTS / "tiny_stories"
    folder = tmp_path / "pretend"
    for path in source.rglob("*"):
        if path.is_file() and "__pycache__" not in path.parts:
            copy = folder / path.relative_to(source)
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_bytes(path.read_bytes())
    settings = folder / "concept.toml"
    text = settings.read_text(encoding="utf-8")
    settings.write_text(text.replace("\nsteps = [", '\ngraphics = ["map"]\nsteps = [', 1), "utf-8")
    with pytest.raises(ConceptError, match="they show checked facts"):
        load_concept(folder, NO_UNIVERSES)


# --- The map, with a world of two square countries ----------------------------------------------


@pytest.fixture
def atlas(tmp_path: Path) -> Path:
    def square(x: int, y: int) -> list:
        return [[x, y], [10, 0], [0, 10], [-10, 0], [0, -10]]

    def country(name: str, arc: int) -> dict:
        return {"type": "Polygon", "arcs": [[arc]], "properties": {"name": name}}

    world = {
        "transform": {"scale": [1, 1], "translate": [0, 0]},
        "arcs": [square(0, 0), square(170, 0)],
        "objects": {"countries": {"geometries": [country("Here", 0), country("Edge", 1)]}},
    }
    path = tmp_path / "atlas.json"
    path.write_text(json.dumps(world), encoding="utf-8")
    return path


def test_a_place_must_be_in_its_country(atlas: Path) -> None:
    assert world_map.countries(atlas) == ["Edge", "Here"]
    [shape] = world_map.draw(5, 5, "Here", atlas)["shapes"]
    assert shape.count("L") == 3  # a square, whole
    assert world_map.draw(10.2, 5, "Here", atlas)["shapes"]  # a harbour, just outside
    for longitude, latitude, country in ((30, 5, "Here"), (5, 5, ""), (5, 5, "None"), (5, 80, "")):
        with pytest.raises(MapError):
            world_map.draw(longitude, latitude, country, atlas)


def test_a_map_can_lie_on_the_date_line(atlas: Path) -> None:
    [shape] = world_map.draw(-179, 5, "", atlas)["shapes"]
    corners = [tuple(map(int, point.split())) for point in shape[1:-1].split("L")]
    assert min(x for x, _ in corners) == 0  # cut at the side of the map
    assert 300 < max(x for x, _ in corners) < 380


@pytest.mark.skipif(not world_map.ATLAS.is_file(), reason="Remotion is not installed")
def test_the_real_outlines() -> None:
    assert len(world_map.countries()) > 200
    [rome], problems = made(
        one("map", ("Rome", "", 5), country="Italy", latitude=41.9, longitude=12.5)
    )
    assert not problems
    assert len(json.dumps(rome)) < 60_000  # it goes to the page with every picture
    wrong = one("map", ("Rome", "", 5), country="France", latitude=41.9, longitude=12.5)
    assert "is not in France" in made(wrong)[1]
