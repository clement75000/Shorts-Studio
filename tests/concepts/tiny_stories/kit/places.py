"""The place of the Tiny Stories kit, with its light. Runs inside Blender.

Spots are positions in meters, and the side toward which someone there would naturally look.
"""

import math
import random
from collections.abc import Callable
from dataclasses import dataclass

import bpy
from mathutils import Vector
from shapes import Shape, lamp, put, surface


@dataclass(frozen=True)
class Place:
    build: Callable[[], None]
    light: dict[str, Callable[[], None]]
    spots: dict[str, tuple[tuple[float, float], tuple[float, float]]]


# --- The garden -------------------------------------------------------------------------------
# The ground is flat where the characters stand, so that their feet always touch it.


def build_garden() -> None:
    dice = random.Random(7)  # noqa: S311 - the same garden every time
    grass = surface("grass", (0.17, 0.42, 0.075), 0.9, relief=0.25, grain=9, variation=0.16)
    blade = surface("blade", (0.23, 0.54, 0.09), 0.8)
    hills = [
        surface("hill_near", (0.20, 0.47, 0.13), 0.95, relief=0.1, grain=3, variation=0.1),
        surface("hill_far", (0.25, 0.50, 0.30), 0.95),
    ]
    s = Shape("ground")
    s.turned([(26.0, -0.4), (26.0, -0.02), (25.0, 0.0)], grass, sides=96)
    s.item()
    s = Shape("hills")
    for i in range(18):  # all around, because the camera can look from any side
        turn = 2 * math.pi * i / 18
        far = i % 2
        out = (9.5 if not far else 15.0) + dice.uniform(-0.8, 0.8)
        wide, high = dice.uniform(3.4, 4.6) + 1.6 * far, dice.uniform(1.3, 2.1) + 1.5 * far
        spot = (out * math.cos(turn), out * math.sin(turn), -0.3)
        s.ball(spot, (wide, wide, high), hills[far], detail=48)
    s.item()

    s = Shape("tuft")
    for i in range(6):
        a = 2.4 * i
        x, y = 0.022 * math.cos(a), 0.022 * math.sin(a)
        tip = (x * 3.6, y * 3.6, 0.085 + 0.018 * (i % 3))
        s.cord(
            [(x, y, -0.01), (x * 1.7, y * 1.7, 0.05), tip], [0.011, 0.009, 0.002], blade, sides=6
        )
    tuft = s.mesh()
    for _ in range(520):
        out, turn = 7.0 * math.sqrt(dice.random()), dice.uniform(0, 2 * math.pi)
        x, y = out * math.cos(turn), out * math.sin(turn)
        if any(math.hypot(x - sx, y - sy) < 0.34 for (sx, sy), _ in SPOTS.values()):
            continue  # feet stand here
        put(tuft, (x, y, 0), turn=dice.uniform(0, 6)).scale = (dice.uniform(0.7, 1.3),) * 3

    stone = surface("stone", (0.45, 0.43, 0.47), 0.85, relief=0.1, grain=6)
    s = Shape("pebble")
    s.ball((0, 0, 0.02), (0.10, 0.075, 0.05), stone)
    pebble = s.mesh()
    for _ in range(26):
        out, turn = dice.uniform(2.3, 6.0), dice.uniform(0, 2 * math.pi)
        spot = (out * math.cos(turn), out * math.sin(turn), 0)
        put(pebble, spot, turn=dice.uniform(0, 6)).scale = (dice.uniform(0.5, 1.6),) * 3

    foot = surface("mushroom_foot", (0.86, 0.74, 0.58), 0.7, softness=0.1)
    dots = surface("mushroom_dots", (0.95, 0.90, 0.80), 0.7)
    meshes = []
    for name, color in (("blue", (0.10, 0.22, 0.62)), ("plum", (0.34, 0.09, 0.42))):
        cap = surface(f"cap_{name}", color, 0.5, softness=0.1)
        s = Shape("mushroom")
        s.turned([(0.17, -0.02), (0.13, 0.25), (0.11, 0.70), (0.13, 0.86)], foot, sides=32)
        s.turned(
            [
                (0.10, 0.80),
                (0.40, 0.76),
                (0.50, 0.80),
                (0.50, 0.88),
                (0.42, 1.04),
                (0.25, 1.18),
                (0.05, 1.23),
            ],
            cap,
            sides=48,
        )
        for i in range(7):
            a, r = 2.4 * i, 0.12 + 0.045 * i
            high = 1.225 - 1.25 * r * r
            s.ball((r * math.cos(a), r * math.sin(a), high), (0.055, 0.055, 0.030), dots, detail=16)
        meshes.append(s.mesh())
    for i, (x, y, size) in enumerate(
        ((-3.1, 2.7, 1.5), (3.3, 3.2, 1.9), (-2.4, 3.5, 0.8), (4.5, -1.8, 1.4), (-4.6, -1.5, 1.7))
    ):
        put(meshes[i % 2], (x, y, 0), turn=i).scale = (size,) * 3


def _sky(low, high, strength: float) -> None:
    """A sky that is paler near the horizon."""
    world = bpy.data.worlds.new("sky")
    bpy.context.scene.world = world
    nodes, links = world.node_tree.nodes, world.node_tree.links
    where, parts = nodes.new("ShaderNodeTexCoord"), nodes.new("ShaderNodeSeparateXYZ")
    ramp = nodes.new("ShaderNodeValToRGB")
    start, end = ramp.color_ramp.elements
    start.position, start.color = 0.02, (*low, 1)
    end.position, end.color = 0.55, (*high, 1)
    links.new(where.outputs["Generated"], parts.inputs[0])
    links.new(parts.outputs["Z"], ramp.inputs["Fac"])
    background = nodes["Background"]
    links.new(ramp.outputs["Color"], background.inputs["Color"])
    background.inputs["Strength"].default_value = strength


def _sun(direction, strength: float, color, soft: float = 0.06) -> None:
    lamp("SUN", -Vector(direction) * 12, (0, 0, 0), color, strength, angle=soft)


def _far(shape: Shape) -> None:
    """Something in the sky. It gives no shadow."""
    shape.item().visible_shadow = False


def _clouds(color, glow: float) -> None:
    puff = surface("sky_cloud", color, 1.0, glow=glow)
    dice = random.Random(3)  # noqa: S311
    s = Shape("sky clouds")
    for i in range(9):
        a, high = 2 * math.pi * (i + dice.uniform(-0.2, 0.2)) / 9, dice.uniform(6.5, 11.0)
        x, y = 23 * math.cos(a), 23 * math.sin(a)
        for k in range(4):
            side = (k - 1.5) * 1.25
            r = (0.8, 1.25, 1.1, 0.7)[k]
            spot = (x - side * math.sin(a), y + side * math.cos(a), high + 0.25 * (k % 2))
            s.ball(spot, (r, r, r * 0.72), puff, detail=20)
    _far(s)


def morning() -> None:
    _sky((0.62, 0.84, 1.0), (0.10, 0.36, 0.86), 0.75)
    _sun((0.55, 0.75, -0.95), 4.2, (1.0, 0.93, 0.80))
    lamp("AREA", (2.5, 3.0, 3.2), (0, 0, 0.7), (0.52, 0.88, 1.0), 90, size=2.5)
    _clouds((1.0, 1.0, 1.0), 0.35)


def sunset() -> None:
    _sky((1.0, 0.44, 0.22), (0.26, 0.20, 0.52), 0.65)
    _sun((0.95, 0.60, -0.55), 4.6, (1.0, 0.56, 0.26))
    lamp("AREA", (2.5, 3.0, 3.0), (0, 0, 0.7), (1.0, 0.52, 0.50), 110, size=2.5)
    lamp("AREA", (-1.5, -4.0, 2.6), (0, 0, 0.7), (1.0, 0.72, 0.60), 45, size=3)
    _clouds((1.0, 0.50, 0.40), 0.30)


def night() -> None:
    _sky((0.10, 0.17, 0.42), (0.012, 0.022, 0.10), 0.8)
    _sun((-0.60, 0.70, -1.0), 1.1, (0.55, 0.70, 1.0))
    lamp("AREA", (-2.4, 3.0, 3.2), (0, 0, 0.7), (0.45, 0.62, 1.0), 120, size=2)
    lamp("AREA", (1.4, -4.0, 2.6), (0, 0, 0.7), (0.66, 0.72, 1.0), 40, size=3)
    dice = random.Random(5)  # noqa: S311
    s = Shape("stars")
    white = surface("star_far", (1.0, 0.95, 0.80), glow=5)
    for _ in range(170):
        turn, up = dice.uniform(0, 2 * math.pi), dice.uniform(0.16, 1.35)
        way = Vector((math.cos(turn) * math.cos(up), math.sin(turn) * math.cos(up), math.sin(up)))
        s.ball(way * 30, dice.uniform(0.035, 0.085), white, detail=8)
    _far(s)
    s = Shape("moon")
    s.ball((8.5, 23.0, 11.5), 2.1, surface("moon", (1.0, 0.90, 0.66), 1.0, glow=1.5), detail=48)
    _far(s)


VIEWER = (0.0, -1.0)
SPOTS = {
    "center": ((0.0, 0.0), VIEWER),
    "near_left": ((-0.52, 0.0), VIEWER),
    "near_right": ((0.52, 0.0), VIEWER),
    "far_left": ((-1.6, 0.25), VIEWER),
    "far_right": ((1.6, 0.25), VIEWER),
    "back": ((0.25, 1.75), VIEWER),
    "over_center": ((0.0, 0.02), VIEWER),
    "over_near_left": ((-0.52, 0.02), VIEWER),
    "over_near_right": ((0.52, 0.02), VIEWER),
    "over_far_left": ((-1.6, 0.27), VIEWER),
    "over_far_right": ((1.6, 0.27), VIEWER),
}
PLACES = {
    "garden": Place(
        build_garden,
        {"morning": morning, "sunset": sunset, "night": night},
        SPOTS,
    ),
}
