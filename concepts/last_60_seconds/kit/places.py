"""The places of the Roman kit, with their light. Runs inside Blender.

Spots are positions in meters, and the side toward which someone there would naturally look.
"""

import itertools
import math
from collections.abc import Callable
from dataclasses import dataclass

import bpy
from mathutils import Vector
from shapes import Shape, lamp, light_beam, put, surface


@dataclass(frozen=True)
class Place:
    build: Callable[[], None]
    light: dict[str, Callable[[], None]]
    spots: dict[str, tuple[tuple[float, float], tuple[float, float]]]


def colors() -> dict[str, bpy.types.Material]:
    return {
        "red": surface(
            "wall_red", (0.235, 0.022, 0.014), 0.55, relief=0.12, grain=6, variation=0.25
        ),
        "black": surface("wall_black", (0.022, 0.018, 0.02), 0.45, relief=0.1, grain=6),
        "ochre": surface(
            "wall_ochre", (0.50, 0.235, 0.05), 0.6, relief=0.12, grain=6, variation=0.18
        ),
        "cream": surface(
            "wall_cream", (0.62, 0.49, 0.33), 0.7, relief=0.15, grain=8, variation=0.1
        ),
        "marble": surface("marble", (0.66, 0.58, 0.49), 0.28, relief=0.03, grain=4, variation=0.16),
        "dark_marble": surface("dark_marble", (0.13, 0.055, 0.045), 0.24, grain=5, variation=0.45),
        "wood": surface("beam_wood", (0.12, 0.05, 0.022), 0.7, relief=0.4, grain=14),
        "gold": surface("trim_gold", (0.75, 0.42, 0.11), 0.35, 1.0),
    }


def _floor(c, left: float, right: float, start: float, end: float, size: float) -> None:
    tiles = []
    for material in (c["marble"], c["dark_marble"]):
        s = Shape("tile")
        s.box((0, 0, -0.03), (size - 0.008, size - 0.008, 0.06), material, 0.006)
        tiles.append(s.mesh())
    s = Shape("ground")
    s.box(
        ((left + right) / 2, (start + end) / 2, -0.07),
        (right - left, end - start, 0.06),
        c["black"],
        0,
    )
    s.item()
    for i in range(round((right - left) / size)):
        for k in range(round((end - start) / size)):
            put(tiles[(i + k) % 2], (left + (i + 0.5) * size, start + (k + 0.5) * size, 0))


def _column(c, height: float) -> bpy.types.Mesh:
    s = Shape("column")
    s.box((0, 0, 0.06), (0.56, 0.56, 0.12), c["marble"], 0.015)
    s.turned(
        [(0.26, 0.12), (0.275, 0.16), (0.26, 0.2), (0.225, 0.22), (0.24, 0.25), (0.215, 0.28)],
        c["marble"],
        sides=48,
    )
    shaft = [(0.2, 0.27), (0.2, 1.1), (0.196, 2.0), (0.176, height - 0.42)]
    s.turned(shaft[:2], c["dark_marble"], sides=48)
    s.turned(shaft[1:], c["marble"], sides=160, flutes=20, depth=0.11)
    top = height - 0.42
    s.turned(
        [
            (0.18, top),
            (0.2, top + 0.03),
            (0.18, top + 0.06),
            (0.2, top + 0.1),
            (0.27, top + 0.26),
            (0.26, top + 0.29),
        ],
        c["gold"],
        sides=48,
    )
    for i in range(12):
        a = 2 * math.pi * i / 12
        x, y = math.cos(a), math.sin(a)
        s.cord(
            [
                (0.19 * x, 0.19 * y, top + 0.06),
                (0.235 * x, 0.235 * y, top + 0.17),
                (0.3 * x, 0.3 * y, top + 0.215),
                (0.31 * x, 0.31 * y, top + 0.18),
            ],
            [0.03, 0.034, 0.022, 0.014],
            c["gold"],
            sides=8,
        )
    s.box((0, 0, height - 0.065), (0.62, 0.62, 0.13), c["marble"], 0.015)
    return s.mesh()


def _panels(
    s: Shape, c, along, x_or_y: float, start: float, end: float, faces: int, count: int
) -> None:
    """Painted panels on a wall. `along` tells whether the wall runs along x or y."""

    def box(middle, high, wide, tall, deep, material, bevel=0.0):
        out = x_or_y + faces * deep / 2
        center = (middle, out, high) if along == "x" else (out, middle, high)
        size = (wide, deep, tall) if along == "x" else (deep, wide, tall)
        s.box(center, size, material, bevel)

    middle, length = (start + end) / 2, end - start
    box(middle, 0.36, length, 0.72, 0.03, c["black"])
    box(middle, 0.76, length, 0.08, 0.055, c["cream"], 0.012)
    each = length / count
    for i in range(count):
        spot = start + each * (i + 0.5)
        box(spot, 1.72, each * 0.86, 1.78, 0.016, c["ochre"])
        box(spot, 1.72, each * 0.86 - 0.06, 1.72, 0.022, c["red"])
        box(spot, 1.72, each * 0.86 - 0.24, 1.54, 0.026, c["ochre"])
        box(spot, 1.72, each * 0.86 - 0.262, 1.518, 0.031, c["red"])
    box(middle, 2.72, length, 0.1, 0.075, c["cream"], 0.015)


# --- The palace hall --------------------------------------------------------------------------
# The curtain hangs in a doorway at y = 0. The hall goes from there toward -y.

SIDE, LENGTH, HEIGHT = 3.3, 10.8, 4.7
DOOR, DOOR_TOP = 0.86, 2.66  # half the width, and the height
WINDOWS = (-1.55, -4.0, -6.45, -8.9)
SUN = Vector((3.4, 1.05, -2.95)).normalized()


def build_hall() -> None:
    c = colors()
    _floor(c, -3.36, 3.36, -10.88, 2.56, 0.56)
    s = Shape("hall")
    # The wall with the doorway, and the small room behind it.
    for side in (-1, 1):
        middle = side * (DOOR + SIDE + 0.1) / 2
        s.box((middle, 0.14, HEIGHT / 2), (SIDE + 0.1 - DOOR, 0.2, HEIGHT), c["cream"], 0)
        start, end = sorted((side * (DOOR + 0.16), side * SIDE))
        _panels(s, c, "x", 0.04, start, end, -1, 1)
        s.box((side * (DOOR + 0.07), 0.1, DOOR_TOP / 2), (0.16, 0.34, DOOR_TOP), c["marble"], 0.015)
        s.box((side * 1.7, 1.4, 1.6), (0.1, 2.4, 3.2), c["ochre"], 0)
    s.box((0, 0.14, (DOOR_TOP + HEIGHT) / 2), (2 * DOOR, 0.2, HEIGHT - DOOR_TOP), c["cream"], 0)
    s.box((0, 0.1, DOOR_TOP + 0.09), (2 * DOOR + 0.42, 0.38, 0.18), c["marble"], 0.02)
    s.box((0, 2.6, 1.6), (3.5, 0.1, 3.2), c["ochre"], 0)
    s.box((0, 1.4, 3.2), (3.5, 2.6, 0.1), c["wood"], 0)
    # Side walls. The left one has high windows.
    s.box((SIDE + 0.1, -LENGTH / 2, HEIGHT / 2), (0.2, LENGTH, HEIGHT), c["cream"], 0)
    _panels(s, c, "y", SIDE, -LENGTH, 0, -1, 5)
    _panels(s, c, "y", -SIDE, -LENGTH, 0, 1, 5)
    low, high, half = 3.15, 4.2, 0.42
    s.box((-SIDE - 0.1, -LENGTH / 2, low / 2), (0.2, LENGTH, low), c["cream"], 0)
    s.box(
        (-SIDE - 0.1, -LENGTH / 2, (high + HEIGHT) / 2), (0.2, LENGTH, HEIGHT - high), c["cream"], 0
    )
    edges = [0.0, *(y + d for y in WINDOWS for d in (half, -half)), -LENGTH]
    for one, two in zip(edges[::2], edges[1::2], strict=True):
        s.box(
            (-SIDE - 0.1, (one + two) / 2, (low + high) / 2),
            (0.2, one - two, high - low),
            c["cream"],
            0,
        )
    # The far wall, with a dark doorway.
    s.box((0, -LENGTH - 0.1, HEIGHT / 2), (2 * SIDE + 0.4, 0.2, HEIGHT), c["cream"], 0)
    _panels(s, c, "x", -LENGTH, -SIDE, SIDE, 1, 5)
    s.box((0, -LENGTH + 0.05, 1.35), (1.7, 0.12, 2.7), c["marble"], 0.02)
    s.box((0, -LENGTH + 0.07, 1.27), (1.35, 0.13, 2.5), c["black"], 0)
    # Ceiling.
    s.box((0, -LENGTH / 2, HEIGHT + 0.1), (2 * SIDE + 0.4, LENGTH + 0.6, 0.2), c["wood"], 0)
    for i in range(10):
        s.box((0, -0.5 - 1.1 * i, HEIGHT - 0.1), (2 * SIDE, 0.18, 0.22), c["wood"], 0.02)
    for side in (-1, 1):
        s.box((side * 2.45, -LENGTH / 2, HEIGHT - 0.3), (0.5, LENGTH, 0.32), c["marble"], 0.02)
    s.item()
    column = _column(c, HEIGHT - 0.45)
    for side in (-1, 1):
        for i in range(4):
            put(column, (side * 2.45, -1.55 - 2.45 * i - 1.22, 0))


def hall_daylight() -> None:
    _sky((0.62, 0.70, 0.85), 0.6)
    _sun(SUN, 9.0)
    beam = light_beam("beam", (1.0, 0.74, 0.44), 0.11)
    for y in WINDOWS:
        _shaft((-SIDE, y, 3.67), 0.42, 0.5, SUN, 5.6, beam)
    lamp("AREA", (-2.6, -4.5, 4.0), (1, -4, 0), (1.0, 0.86, 0.68), 150, size=5)
    lamp("AREA", (0.4, -3.4, 4.2), (0, -0.4, 0.9), (1.0, 0.82, 0.62), 95, size=1.6)
    lamp("AREA", (1.6, -4.6, 3.2), (-0.4, -7.5, 1.0), (1.0, 0.84, 0.66), 60, size=1.5)
    lamp("AREA", (-0.9, -2.3, 0.7), (0, 0, 0.1), (1.0, 0.84, 0.66), 24, size=0.8)
    lamp("AREA", (1.2, 2.2, 2.8), (0, 0.2, 1.2), (0.72, 0.82, 1.0), 46, size=1.0)
    lamp("AREA", (-1.4, 1.0, 2.2), (0, 0.2, 1.4), (1.0, 0.72, 0.45), 30, size=0.6)


def hall_golden() -> None:
    _sky((0.80, 0.42, 0.24), 0.25)
    _sun(Vector((3.4, 0.9, -2.0)).normalized(), 8.0, (1.0, 0.56, 0.26))
    lamp("AREA", (-2.6, -4.5, 4.0), (1, -4, 0), (1.0, 0.62, 0.36), 75, size=5)
    lamp("AREA", (0.4, -3.4, 4.2), (0, -0.4, 0.9), (1.0, 0.66, 0.4), 60, size=1.6)
    lamp("AREA", (1.2, 2.2, 2.8), (0, 0.2, 1.2), (0.7, 0.7, 1.0), 20, size=1.0)


def hall_lamps() -> None:
    _sky((0.10, 0.14, 0.28), 0.12)
    for x, y in ((-1.7, -0.7), (1.75, -4.0), (-1.75, -6.4), (1.75, -8.8)):
        lamp("POINT", (x, y, 1.7), (0, 0, 0), (1.0, 0.45, 0.15), 38, shadow_soft_size=0.12)
    lamp("AREA", (0.4, -3.4, 4.2), (0, -0.4, 0.9), (0.45, 0.58, 1.0), 16, size=2)
    lamp("AREA", (1.2, 2.2, 2.8), (0, 0.2, 1.2), (0.45, 0.58, 1.0), 12, size=1.0)
    lamp("POINT", (-1.3, 0.9, 1.6), (0, 0, 0), (1.0, 0.45, 0.15), 8, shadow_soft_size=0.1)


# --- The palace corridor ----------------------------------------------------------------------
# It goes from the viewer, at y = 0, toward +y. Columns on the right open to a courtyard.

NARROW, LONG, LOW = 1.35, 12.0, 3.7


def build_corridor() -> None:
    c = colors()
    _floor(c, -1.4, 3.08, -2.8, 12.32, 0.56)
    s = Shape("corridor")
    middle = (LONG - 2.8) / 2
    s.box((-NARROW - 0.1, middle, LOW / 2), (0.2, LONG + 2.8, LOW), c["cream"], 0)
    _panels(s, c, "y", -NARROW, -2.8, LONG, 1, 7)
    s.box((0.4, LONG + 0.1, LOW / 2), (4.4, 0.2, LOW), c["cream"], 0)
    _panels(s, c, "x", LONG, -NARROW, NARROW + 0.6, -1, 2)
    s.box((0, LONG, 1.2), (1.15, 0.12, 2.4), c["marble"], 0.02)
    s.box((0, LONG - 0.02, 1.13), (0.9, 0.12, 2.26), c["black"], 0)
    s.box((0.2, middle, LOW + 0.1), (3.6, LONG + 2.8, 0.2), c["wood"], 0)
    for i in range(13):
        s.box((0.1, -2.2 + 1.1 * i, LOW - 0.09), (3.0, 0.16, 0.2), c["wood"], 0.02)
    s.box((NARROW + 0.3, middle, LOW - 0.3), (0.5, LONG + 2.8, 0.3), c["marble"], 0.02)
    s.item()
    column = _column(c, LOW - 0.45)
    for i in range(7):
        put(column, (NARROW + 0.3, -1.6 + 2.2 * i, 0))


def corridor_daylight() -> None:
    _sky((0.70, 0.76, 0.88), 0.9)
    _sun(Vector((-2.2, 1.1, -2.1)).normalized(), 7.0)
    lamp("AREA", (4.2, 4.5, 2.6), (0, 4.5, 1.0), (1.0, 0.88, 0.72), 150, size=6)
    lamp("AREA", (0.2, -2.4, 2.8), (0, 1.0, 0.2), (1.0, 0.84, 0.66), 22, size=1.5)


def corridor_golden() -> None:
    _sky((0.85, 0.45, 0.26), 0.6)
    _sun(Vector((-2.8, 1.0, -1.35)).normalized(), 7.0, (1.0, 0.55, 0.25))
    lamp("AREA", (4.2, 4.5, 2.6), (0, 4.5, 1.0), (1.0, 0.6, 0.35), 90, size=6)


def corridor_lamps() -> None:
    _sky((0.09, 0.13, 0.27), 0.25)
    for y in (1.0, 5.5, 10.0):
        lamp("POINT", (-1.0, y, 1.7), (0, 0, 0), (1.0, 0.45, 0.15), 26, shadow_soft_size=0.12)
    lamp("AREA", (4.2, 4.5, 3.2), (0, 4.5, 0.5), (0.4, 0.55, 1.0), 45, size=6)


# --- Light ------------------------------------------------------------------------------------


def _sky(color, strength: float) -> None:
    world = bpy.data.worlds.new("sky")
    bpy.context.scene.world = world
    background = world.node_tree.nodes["Background"]
    background.inputs["Color"].default_value = (*color, 1)
    background.inputs["Strength"].default_value = strength


def _sun(direction: Vector, strength: float, color=(1.0, 0.83, 0.62)) -> None:
    lamp("SUN", -direction * 12, (0, 0, 0), color, strength, angle=0.012)


def _shaft(start, half_wide, half_high, direction: Vector, length: float, material) -> None:
    """A round shaft of light from a window in a wall that runs along y."""
    s = Shape("shaft")
    fade = s.bm.verts.layers.float_color.new("fade")
    x, y, z = start
    sides, steps, rings = 32, 12, []
    for step in range(steps + 1):
        part, ring = step / steps, []
        bright = min(1.0, part / 0.1) * (1 - part) ** 1.5  # it appears softly, then dies out
        for side in range(sides):
            turn = math.tau * side / sides
            spot = Vector((x, y + math.cos(turn) * half_wide, z + math.sin(turn) * half_high))
            vert = s.bm.verts.new(spot + direction * (length * part))
            vert[fade] = (bright, bright, bright, 1)
            ring.append(vert)
        rings.append(ring)
    for one, two in itertools.pairwise(rings):
        for a in range(sides):
            b = (a + 1) % sides
            s.bm.faces.new((one[a], one[b], two[b], two[a]))
    s._finish([v for ring in rings for v in ring], material, True)
    thing = s.item()
    thing.visible_shadow = False
    thing["see_through"] = True


TO_CURTAIN, FROM_CURTAIN = (0.0, 1.0), (0.0, -1.0)
PLACES = {
    "palace_hall": Place(
        build_hall,
        {"daylight": hall_daylight, "golden": hall_golden, "lamps": hall_lamps},
        {
            "curtain_rail": ((0.0, -0.09), FROM_CURTAIN),
            "behind_curtain": ((0.0, 0.24), FROM_CURTAIN),
            "before_curtain": ((0.0, -0.74), TO_CURTAIN),
            "center": ((0.10, -1.59), TO_CURTAIN),
            "column": ((-1.25, -4.3), TO_CURTAIN),
            "far_end": ((0.2, -8.8), TO_CURTAIN),
        },
    ),
    "palace_corridor": Place(
        build_corridor,
        {"daylight": corridor_daylight, "golden": corridor_golden, "lamps": corridor_lamps},
        {
            "near": ((0.0, 0.0), (0.0, -1.0)),
            "middle": ((-0.35, 2.6), (0.0, -1.0)),
            "far": ((0.0, 8.5), (0.0, -1.0)),
        },
    ),
}
