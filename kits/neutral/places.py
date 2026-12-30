"""The empty places of the neutral kit, with their light. Runs inside Blender.

Spots are positions in meters, and the side toward which someone there would naturally look. The
viewer is at -y. Nothing here may show a time or a country: Claude builds the real place.
"""

from collections.abc import Callable
from dataclasses import dataclass

import bpy
from mathutils import Vector
from shapes import Shape, lamp, surface

VIEWER = (0.0, -1.0)
SUN = Vector((2.4, 1.3, -2.2)).normalized()  # from the left, where the room has its opening
LOW_SUN = Vector((3.0, 1.0, -0.95)).normalized()


@dataclass(frozen=True)
class Place:
    build: Callable[[], None]
    light: dict[str, Callable[[], None]]
    spots: dict[str, tuple[tuple[float, float], tuple[float, float]]]


def _gray(name: str, shade: float) -> bpy.types.Material:
    return surface(name, (shade, shade, shade), 0.85, relief=0.08, grain=9, variation=0.08)


# --- Open ground ------------------------------------------------------------------------------


def build_ground() -> None:
    s = Shape("ground")
    s.box((0, 0, -0.05), (240, 240, 0.1), _gray("plain_ground", 0.30), 0)
    s.item()


def ground_daylight() -> None:
    _sky((0.52, 0.64, 0.82), 0.7)
    _sun(SUN, 4.5, (1.0, 0.95, 0.88))


def ground_golden() -> None:
    _sky((0.72, 0.52, 0.42), 0.4)
    _sun(LOW_SUN, 5.0, (1.0, 0.62, 0.34))


def ground_overcast() -> None:
    _sky((0.66, 0.69, 0.73), 1.1)
    lamp("AREA", (-3, -4, 6), (0, 0, 1), (0.95, 0.97, 1.0), 260, size=6)


def ground_night() -> None:
    _sky((0.10, 0.14, 0.26), 0.28)
    lamp("AREA", (3, 4, 6), (0, 0, 0.8), (0.50, 0.62, 1.0), 150, size=5)
    lamp("AREA", (-3.4, -1.6, 2.2), (0, 0, 1.1), (1.0, 0.66, 0.38), 95, size=0.8)


# --- Empty room -------------------------------------------------------------------------------

WIDE, FRONT, BACK, HIGH = 3.2, -4.5, 3.6, 3.2  # half the width, then y from front to back
OPENING = (-1.4, 1.4, 0.0, 2.5)  # from, to, bottom and top, in the left wall


def build_room() -> None:
    wall, floor = _gray("plain_wall", 0.42), _gray("plain_floor", 0.26)
    middle, long = (FRONT + BACK) / 2, BACK - FRONT
    s = Shape("room")
    s.box((0, middle, -0.05), (2 * WIDE + 0.4, long + 0.4, 0.1), floor, 0)
    s.box((0, middle, HIGH + 0.05), (2 * WIDE + 0.4, long + 0.4, 0.1), wall, 0)
    s.box((0, BACK + 0.1, HIGH / 2), (2 * WIDE + 0.4, 0.2, HIGH), wall, 0)
    s.box((0, FRONT - 0.1, HIGH / 2), (2 * WIDE + 0.4, 0.2, HIGH), wall, 0)
    s.box((WIDE + 0.1, middle, HIGH / 2), (0.2, long, HIGH), wall, 0)
    start, end, _, top = OPENING
    for one, two in ((FRONT, start), (end, BACK)):
        s.box((-WIDE - 0.1, (one + two) / 2, HIGH / 2), (0.2, two - one, HIGH), wall, 0)
    over = (-WIDE - 0.1, (start + end) / 2, (top + HIGH) / 2)
    s.box(over, (0.2, end - start, HIGH - top), wall, 0)
    s.box((-WIDE - 15.2, 0, -0.06), (30, 60, 0.1), floor, 0)  # the ground outside
    s.item()


def _through_the_opening(color, energy: float) -> None:
    lamp("AREA", (-WIDE - 0.3, 0, 1.6), (0, 0, 0.9), color, energy, size=2.4)


def _fill(color, energy: float) -> None:
    lamp("AREA", (0.8, -3.6, 2.9), (0, 0.4, 0.9), color, energy, size=2.5)


def room_daylight() -> None:
    _sky((0.60, 0.70, 0.85), 0.8)
    _sun(SUN, 5.0, (1.0, 0.95, 0.88))
    _through_the_opening((0.92, 0.95, 1.0), 170)
    _fill((1.0, 0.96, 0.92), 45)


def room_golden() -> None:
    _sky((0.80, 0.52, 0.36), 0.4)
    _sun(LOW_SUN, 5.5, (1.0, 0.60, 0.32))
    _through_the_opening((1.0, 0.68, 0.42), 130)
    _fill((1.0, 0.80, 0.62), 30)


def room_overcast() -> None:
    _sky((0.66, 0.69, 0.73), 0.9)
    _through_the_opening((0.90, 0.95, 1.0), 200)
    _fill((0.95, 0.97, 1.0), 50)


def room_night() -> None:
    _sky((0.08, 0.11, 0.22), 0.2)
    _through_the_opening((0.45, 0.58, 1.0), 45)
    lamp("POINT", (1.9, -1.2, 1.9), (0, 0, 0), (1.0, 0.62, 0.32), 70, shadow_soft_size=0.15)


# --- Light ------------------------------------------------------------------------------------


def _sky(color, strength: float) -> None:
    world = bpy.data.worlds.new("sky")
    bpy.context.scene.world = world
    background = world.node_tree.nodes["Background"]
    background.inputs["Color"].default_value = (*color, 1)
    background.inputs["Strength"].default_value = strength


def _sun(direction: Vector, strength: float, color) -> None:
    lamp("SUN", -direction * 12, (0, 0, 0), color, strength, angle=0.012)


PLACES = {
    "open_ground": Place(
        build_ground,
        {
            "daylight": ground_daylight,
            "golden": ground_golden,
            "overcast": ground_overcast,
            "night": ground_night,
        },
        {
            "front": ((0.0, -1.6), VIEWER),
            "center": ((0.0, 0.0), VIEWER),
            "left": ((-1.4, 0.0), VIEWER),
            "right": ((1.4, 0.0), VIEWER),
            "back": ((0.3, 2.8), VIEWER),
            "far": ((0.8, 11.0), VIEWER),
        },
    ),
    "empty_room": Place(
        build_room,
        {
            "daylight": room_daylight,
            "golden": room_golden,
            "overcast": room_overcast,
            "night": room_night,
        },
        {
            "front": ((0.0, -1.6), VIEWER),
            "center": ((0.0, 0.0), VIEWER),
            "left": ((-1.7, 0.0), VIEWER),
            "right": ((1.7, 0.0), VIEWER),
            "back": ((0.3, 2.3), VIEWER),
        },
    ),
}
