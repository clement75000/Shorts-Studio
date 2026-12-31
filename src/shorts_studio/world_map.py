"""The outlines of the land around a place, for a small map on the screen.

They come from Natural Earth, which is in the public domain, in the package `world-atlas` of the
project in `remotion/`. The borders are those of today, so they only serve to check a place: a
map never shows them, because the stories come from any time.
"""

import json
import math
from collections.abc import Sequence
from functools import cache
from pathlib import Path
from typing import Any

from shorts_studio.paths import REMOTION

ATLAS = REMOTION / "node_modules" / "world-atlas" / "countries-50m.json"
WIDTH, HEIGHT = 760, 560  # of the map, in pixels
DEGREES = 16.0  # from its top to its bottom
FARTHEST = 75.0  # degrees from the equator; closer to a pole, the shapes would be wrong
COAST = 0.3  # degrees; the outlines are not exact, and a harbour may lie just outside

type Point = tuple[float, float]
type Ring = list[Point]


class MapError(Exception):
    """There is no map of this place. The message says why."""


def countries(atlas: Path = ATLAS) -> list[str]:
    """Empty if the outlines are not installed."""
    return sorted(_atlas(atlas)) if atlas.is_file() else []


def draw(longitude: float, latitude: float, country: str, atlas: Path = ATLAS) -> dict[str, Any]:
    """The land around a place, after a check that the place is in this country of today.

    An empty country means that the place is at sea.
    """
    if not atlas.is_file():
        raise MapError("the outlines of the world are not installed")
    if not (-180 <= longitude <= 180 and abs(latitude) <= FARTHEST):
        raise MapError("the place is too close to a pole, or is not on the Earth")
    land = _atlas(atlas)
    if country and country not in land:
        raise MapError(f"{country} is not a country of the map")
    if country and not _is_near(longitude, latitude, land[country]):
        raise MapError(f"{latitude:.2f}, {longitude:.2f} is not in {country}")
    if not country and any(_is_in(longitude, latitude, rings) for rings in land.values()):
        raise MapError(f"{latitude:.2f}, {longitude:.2f} is on land, not at sea")
    scale = HEIGHT / DEGREES
    across = scale * math.cos(math.radians(latitude))

    def flat(point: Point, turn: int) -> Point:
        x = WIDTH / 2 + (point[0] + turn - longitude) * across
        return x, HEIGHT / 2 - (point[1] - latitude) * scale

    shapes = []
    for rings in land.values():
        for turn in (-360, 0, 360):  # the map may lie on both sides of the date line
            parts = [_inside([flat(point, turn) for point in ring]) for ring in rings]
            if path := "".join(_path(part) for part in parts):
                shapes.append(path)
    return {"shapes": shapes, "width": WIDTH, "height": HEIGHT}


def _is_near(longitude: float, latitude: float, rings: Sequence[Ring]) -> bool:
    steps = (0, COAST, -COAST)
    return any(_is_in(longitude + x, latitude + y, rings) for x in steps for y in steps)


def _is_in(x: float, y: float, rings: Sequence[Ring]) -> bool:
    inside = False
    for ring in rings:
        for (x1, y1), (x2, y2) in zip(ring, ring[1:], strict=False):
            if (y1 > y) != (y2 > y) and x < x1 + (y - y1) / (y2 - y1) * (x2 - x1):
                inside = not inside
    return inside


def _inside(ring: Ring) -> Ring:
    """The part of a ring that is on the map: it is cut along one side after the other."""
    for axis, limit, sign in ((0, 0, 1), (0, WIDTH, -1), (1, 0, 1), (1, HEIGHT, -1)):
        cut: Ring = []
        for one, two in zip(ring, ring[1:] + ring[:1], strict=True):
            in_one, in_two = ((point[axis] - limit) * sign >= 0 for point in (one, two))
            if in_one:
                cut.append(one)
            if in_one != in_two:
                part = (limit - one[axis]) / (two[axis] - one[axis])
                cut.append((one[0] + part * (two[0] - one[0]), one[1] + part * (two[1] - one[1])))
        ring = cut
        if not ring:
            break
    return ring


def _path(ring: Ring) -> str:
    """The ring for an SVG drawing, without the points that nobody could tell apart."""
    points = list(dict.fromkeys((round(x), round(y)) for x, y in ring))
    if len(points) < 3:
        return ""
    return "M" + "L".join(f"{x} {y}" for x, y in points) + "Z"


@cache
def _atlas(path: Path) -> dict[str, list[Ring]]:
    """Every country with its rings, from the format TopoJSON: shared lines, saved as steps."""
    data = json.loads(path.read_text(encoding="utf-8"))
    (sx, sy), (tx, ty) = data["transform"]["scale"], data["transform"]["translate"]
    arcs = []
    for steps in data["arcs"]:
        x = y = 0
        arc = []
        for dx, dy in steps:
            x, y = x + dx, y + dy
            arc.append((x * sx + tx, y * sy + ty))
        arcs.append(arc)

    def ring(numbers: Sequence[int]) -> Ring:
        points: Ring = []
        for number in numbers:
            arc = arcs[number] if number >= 0 else arcs[~number][::-1]
            points += arc[1:] if points else arc
        return points

    found: dict[str, list[Ring]] = {}
    for item in data["objects"]["countries"]["geometries"]:
        parts = item.get("arcs", [])
        polygons = [parts] if item["type"] == "Polygon" else parts
        rings = [ring(numbers) for polygon in polygons for numbers in polygon]
        found.setdefault(item["properties"]["name"], []).extend(rings)
    return found
