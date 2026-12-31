"""The creature and the things of the Tiny Stories kit. Runs inside Blender.

Round shapes, like clay toys. Each model is a tree of joints that `moves.py` turns. Sizes are in
meters, and models look toward -Y.
"""

import math

import bpy
from actors import Actor
from moves import DROPS, LEG, PETALS
from shapes import Shape, lamp, put, surface

FOOT = 0.055  # meters, from the ankle to the floor
HEAD = 0.30  # above the hips


def colors() -> dict[str, bpy.types.Material]:
    return {
        "coral": surface("coral", (0.86, 0.17, 0.09), 0.6, softness=0.18, relief=0.03, grain=30),
        "cream": surface("cream", (0.95, 0.66, 0.42), 0.6, softness=0.18, relief=0.03, grain=30),
        "blush": surface("blush", (0.95, 0.10, 0.10), 0.7, softness=0.1),
        "eye": surface("eye", (0.012, 0.008, 0.02), 0.12),
        "shine": surface("shine", (1.0, 1.0, 1.0), 0.2, glow=0.7),
        "line": surface("line", (0.10, 0.018, 0.02), 0.6),
        "mouth": surface("mouth", (0.16, 0.012, 0.02), 0.5),
        "tongue": surface("tongue", (0.85, 0.16, 0.18), 0.5),
        "leaf": surface("leaf", (0.13, 0.46, 0.06), 0.55, relief=0.05, grain=18),
        "stem": surface("stem", (0.10, 0.34, 0.06), 0.6),
        "petal": surface("petal", (0.80, 0.16, 0.55), 0.55, softness=0.15),
        "pollen": surface("pollen", (1.0, 0.55, 0.05), 0.8, relief=0.5, grain=60),
        "cloud": surface("cloud", (0.86, 0.91, 1.0), 0.9, softness=0.3),
        "rain": surface("rain", (0.10, 0.42, 0.95), 0.1, glow=0.15),
        "star": surface("star", (1.0, 0.42, 0.03), 0.45, glow=1.3),
    }


def _melt(thing: bpy.types.Object, size: float, times: int = 8) -> None:
    """Joins round parts into one soft shape."""
    melt = thing.modifiers.new("melt", "REMESH")
    melt.mode, melt.voxel_size, melt.use_smooth_shade = "VOXEL", size, True
    smooth = thing.modifiers.new("smooth", "SMOOTH")
    smooth.factor, smooth.iterations = 0.6, times


def _leaf(s: Shape, length: float, wide: float, material, bend: float = 0.25) -> None:
    """A leaf that grows from the origin along +Z, and bends toward +Y."""
    rows = []
    for i in range(15):
        part = i / 14
        half = wide * math.sin(math.pi * part**0.8) ** 0.8 if 0 < part < 1 else 0.004
        row = []
        for k in range(9):
            u = k / 4 - 1
            y = bend * length * part**2 + 0.25 * half * abs(u)
            row.append((half * u, y, length * part))
        rows.append(row)
    s.sheet(rows, material)


# --- The creature -----------------------------------------------------------------------------


def _on_face(x: float, z: float) -> float:
    """The front of the head at this place, so that nothing floats before it."""
    inside = 1 - (x / 0.335) ** 2 - ((z - 0.27) / 0.30) ** 2
    return -0.31 * math.sqrt(max(0.0, inside))


def _face(head, c) -> dict[str, bpy.types.Object]:
    parts = {}
    for side, name in ((-1, "r"), (1, "l")):
        x, z = side * 0.125, 0.275
        front = _on_face(x, z)
        eye = Shape("eye")
        eye.ball((0, 0, 0), (0.052, 0.026, 0.070), c["eye"], (0, 0, side * 20), detail=32)
        eye.ball((-0.016, -0.0225, 0.026), (0.017, 0.009, 0.019), c["shine"], detail=16)
        eye.ball((0.017, -0.0235, -0.022), (0.008, 0.005, 0.009), c["shine"], detail=12)
        parts[f"eye_{name}"] = eye.item(head, (x, front, z))
        joy = Shape("joy")
        arc = [(0.05 * math.cos(a), 0, 0.042 * math.sin(a)) for a in _turns(12, 170, 9)]
        joy.cord(arc, 0.0115, c["line"])
        parts[f"joy_{name}"] = joy.item(head, (x, front - 0.008, z - 0.012))
        brow = Shape("brow")
        brow.limb((-0.028, 0, 0), (0.028, 0, 0), 0.0095, c["line"], sides=10)
        high = 0.392
        parts[f"brow_{name}"] = brow.item(head, (x, _on_face(x, high) - 0.006, high))
        cheek = Shape("cheek")
        cx, cz = side * 0.205, 0.192
        turn = (0, 0, side * 40)
        cheek.ball((cx, _on_face(cx, cz) + 0.004, cz), (0.042, 0.010, 0.027), c["blush"], turn)
        cheek.item(head)
    middle = 0.180
    front = _on_face(0, middle)
    for name, start, end in (("smile", 200, 340), ("frown", 25, 155)):
        s = Shape(name)
        arc = [(0.040 * math.cos(a), 0, 0.030 * math.sin(a)) for a in _turns(start, end, 9)]
        s.cord(arc, 0.0085, c["line"])
        low = 0.014 if name == "smile" else -0.020
        parts[name] = s.item(head, (0, front - 0.006, middle + low))
    s = Shape("gape")
    s.ball((0, 0, 0), (0.044, 0.014, 0.046), c["mouth"], detail=28)
    s.ball((0, -0.0085, -0.022), (0.026, 0.010, 0.017), c["tongue"], detail=18)
    parts["gape"] = s.item(head, (0, front, middle - 0.008))
    return parts


def _turns(start: float, end: float, count: int) -> list[float]:
    return [math.radians(start + (end - start) * i / (count - 1)) for i in range(count)]


def sprout(name: str) -> Actor:
    c = colors()
    root = put(None, name=name)
    hips = put(None, (0, 0, LEG + FOOT), root)
    spine = put(None, (0, 0, 0), hips)
    head = put(None, (0, 0, HEAD), spine)
    joints = {"root": root, "hips": hips, "spine": spine, "head": head}

    s = Shape("body")
    s.ball((0, 0, 0.13), (0.205, 0.180, 0.205), c["coral"], detail=48)
    s.ball((0, 0.01, 0.29), (0.150, 0.135, 0.12), c["coral"], detail=36)
    _melt(s.item(spine), 0.012)
    s = Shape("belly")
    s.ball((0, -0.052, 0.120), (0.148, 0.140, 0.155), c["cream"], detail=48)
    s.item(spine)

    s = Shape("head")
    s.ball((0, 0, 0.27), (0.335, 0.310, 0.300), c["coral"], detail=64)
    for side in (-1, 1):  # small round ears
        s.ball((side * 0.245, 0.02, 0.505), (0.078, 0.052, 0.078), c["coral"], detail=32)
    _melt(s.item(head), 0.012, 5)
    joints |= _face(head, c)
    leaf = put(None, (0, 0.01, 0.555), head)
    s = Shape("sprig")
    s.cord([(0, 0, -0.02), (0, 0.004, 0.05), (0, 0.02, 0.10)], [0.017, 0.013, 0.011], c["stem"])
    s.item(leaf)
    for side in (-1, 1):
        s = Shape("leaf")
        _leaf(s, 0.20, 0.062, c["leaf"])
        blade = s.item(leaf, (0, 0.018, 0.092), thickness=0.010)
        blade.rotation_euler = (0, math.radians(side * 52), 0)
    joints["leaf"] = leaf

    for side, letter in ((1, "l"), (-1, "r")):
        arm = put(None, (side * 0.150, -0.01, 0.275), spine)
        s = Shape("arm")
        s.limb((0, 0, 0), (0, 0, -0.125), 0.050, c["coral"], 0.046)
        s.item(arm)
        fore = put(None, (0, 0, -0.125), arm)
        s = Shape("hand")
        s.limb((0, 0, 0), (0, 0, -0.085), 0.046, c["coral"], 0.050)
        s.ball((0, 0, -0.115), (0.058, 0.055, 0.060), c["coral"], detail=28)
        s.ball((0, -0.052, -0.100), (0.021, 0.026, 0.024), c["coral"], detail=18)  # thumb
        _melt(s.item(fore), 0.007, 5)
        joints |= {f"arm_{letter}": arm, f"fore_{letter}": fore}
        leg = put(None, (side * 0.095, 0, 0), hips)
        s = Shape("leg")
        s.limb((0, 0, 0.03), (0, 0, -LEG), 0.068, c["coral"], 0.056)
        s.item(leg)
        foot = put(None, (0, 0, -LEG), leg)
        s = Shape("foot")
        s.ball((0, -0.035, 0.008), (0.074, 0.112, 0.063), c["cream"], detail=36)
        for vert in s.bm.verts:  # a flat sole
            vert.co.z = max(vert.co.z, -FOOT)
        s.item(foot)
        joints |= {f"leg_{letter}": leg, f"foot_{letter}": foot}
    focus = {
        "face": ("head", (0, -0.1, 0.27)),
        "body": ("spine", (0, 0, 0.28)),
        "hand": ("fore_r", (0, 0, -0.11)),
        "feet": ("root", (0, -0.03, 0.12)),
    }
    actor = Actor(root, joints, 1.35, focus)
    actor.close = 1.4  # its head is wider than a person's
    return actor


# --- Things -----------------------------------------------------------------------------------


def _focus(high: float) -> dict[str, tuple[str, tuple[float, float, float]]]:
    return {part: ("root", (0, 0, high)) for part in ("face", "body", "hand", "feet")}


def flower(name: str) -> Actor:
    c = colors()
    root = put(None, name=name)
    stem = put(None, (0, 0, 0), root)
    s = Shape("stem")
    s.cord(
        [(0, 0, -0.03), (0.008, 0, 0.25), (-0.006, 0, 0.50), (0, 0, 0.74)],
        [0.034, 0.028, 0.025, 0.026],
        c["stem"],
    )
    s.item(stem)
    joints = {"root": root, "stem": stem}
    for side, letter in ((1, "l"), (-1, "r")):
        blade = put(None, (0, 0, 0.20 + 0.07 * (side > 0)), stem)
        s = Shape("blade")
        _leaf(s, 0.33, 0.082, c["leaf"], 0.10)
        s.item(blade, thickness=0.012).rotation_euler = (0, math.radians(side * 56), 0)
        joints[f"leaf_{letter}"] = blade
    neck = put(None, (0, 0, 0.74), stem)
    joints["neck"] = neck
    s = Shape("heart")
    s.limb((0, 0, -0.01), (0, 0, 0.05), 0.027, c["stem"], 0.034)
    s.ball((0, 0, 0.055), (0.062, 0.062, 0.040), c["stem"], detail=24)
    s.ball((0, 0, 0.088), (0.074, 0.074, 0.042), c["pollen"], detail=32)
    s.item(neck)
    for i in range(PETALS):
        holder = put(None, (0, 0, 0.065), neck, turn=2 * math.pi * i / PETALS)
        petal = put(None, (0, -0.045, 0), holder)
        s = Shape("petal")
        _leaf(s, 0.25, 0.088, c["petal"], 0.20)  # it bends inward, over the heart
        s.item(petal, thickness=0.014)
        joints[f"petal_{i}"] = petal
    return Actor(root, joints, 1.1, _focus(0.62) | {"face": ("neck", (0, 0, 0.08))})


def little_cloud(name: str) -> Actor:
    c = colors()
    root = put(None, name=name)
    high = put(None, (0, 0, 1.72), root)
    s = Shape("cloud")
    for x, y, z, r in (
        (0, 0, 0.02, 0.21),
        (-0.21, 0.01, -0.02, 0.155),
        (0.21, 0.01, -0.02, 0.155),
        (-0.11, 0.02, 0.13, 0.155),
        (0.12, 0.02, 0.12, 0.145),
        (0.34, 0.0, -0.055, 0.095),
        (-0.34, 0.0, -0.055, 0.095),
    ):
        s.ball((x, y, z), (r, r * 0.86, r * 0.92), c["cloud"], detail=36)
    _melt(s.item(high), 0.014, 6)
    s = Shape("sleepy")
    for side in (-1, 1):
        arc = [
            (side * 0.082 + 0.028 * math.cos(a), -0.186, 0.028 + 0.020 * math.sin(a))
            for a in _turns(200, 340, 9)
        ]
        s.cord(arc, 0.0075, c["line"])
        s.ball((side * 0.138, -0.166, -0.012), (0.026, 0.010, 0.016), c["blush"], detail=16)
    mouth = [
        (0.02 * math.cos(a), -0.190, -0.008 + 0.014 * math.sin(a)) for a in _turns(200, 340, 7)
    ]
    s.cord(mouth, 0.0065, c["line"])
    s.item(high)
    joints = {"root": root, "cloud": high}
    drop = Shape("drop")
    drop.turned(
        [
            (0.002, 0.062),
            (0.012, 0.036),
            (0.022, 0.012),
            (0.026, -0.006),
            (0.019, -0.024),
            (0.004, -0.032),
        ][::-1],
        c["rain"],
        sides=16,
    )
    mesh = drop.mesh()
    for i in range(DROPS):  # spread like the seeds of a sunflower
        a, r = 2.4 * i, 0.27 * math.sqrt((i + 0.5) / DROPS)
        joints[f"drop_{i}"] = put(mesh, (r * math.cos(a) * 1.15, r * math.sin(a) * 0.7, 1.55), root)
    return Actor(root, joints, 2.1, _focus(1.74))


def star(name: str) -> Actor:
    c = colors()
    root = put(None, name=name)
    middle = put(None, (0, 0, 0), root)
    s = Shape("star")
    count = 120
    rings = []
    for flat, out in ((-0.050, 0.55), (-0.034, 0.86), (0.0, 1.0), (0.034, 0.86), (0.050, 0.55)):
        ring = []
        for i in range(count):
            a = 2 * math.pi * i / count
            r = (0.140 + 0.046 * math.cos(5 * a)) * out
            ring.append(s.bm.verts.new((r * math.sin(a), flat, r * math.cos(a))))
        rings.append(ring)
    for one, two in zip(rings, rings[1:], strict=False):
        for i in range(count):
            k = (i + 1) % count
            s.bm.faces.new((one[i], one[k], two[k], two[i]))
    for ring, flat in ((rings[0], -0.060), (rings[-1], 0.060)):
        point = s.bm.verts.new((0, flat, 0))
        for i in range(count):
            s.bm.faces.new((ring[i], ring[(i + 1) % count], point))
    s._finish(list(s.bm.verts), c["star"])
    _melt(s.item(middle), 0.007, 6)
    s = Shape("sleepy")
    for side in (-1, 1):
        s.ball((side * 0.040, -0.061, 0.018), (0.013, 0.008, 0.018), c["eye"], detail=16)
        s.ball((side * 0.066, -0.056, -0.010), (0.013, 0.006, 0.008), c["blush"], detail=12)
    s.cord(
        [(0.016 * math.cos(a), -0.063, -0.006 + 0.012 * math.sin(a)) for a in _turns(200, 340, 7)],
        0.0045,
        c["line"],
    )
    s.item(middle)
    # The light hangs from a joint, so that a pose can make it weaker.
    glow = put(None, (0, 0, 0), middle)
    light = lamp("POINT", (0, -0.16, 0.05), (0, 0, 0), (1.0, 0.60, 0.22), 9, shadow_soft_size=0.12)
    light.parent = glow
    return Actor(
        root,
        {"root": root, "star": middle, "light": glow},
        0.4,
        {part: ("star", (0, 0, 0)) for part in ("face", "body", "hand", "feet")},
    )


MODELS = {"sprout": sprout, "flower": flower, "little_cloud": little_cloud, "star": star}
