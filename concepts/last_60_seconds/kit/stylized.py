"""The people and things of the Roman kit, in the stylized look. Runs inside Blender.

They are toys, not reconstructions: big heads, round shapes, a few clear details. Each model is a
tree of joints that `moves.py` turns. Sizes are in meters, and models look toward -Y.
"""

import math

import bpy
from actors import Actor
from mathutils import Matrix, Vector
from moves import RADIUS, THIGH
from shapes import Shape, lamp, put, surface

HIPS = 0.80
SHIN = 0.36
SHOULDERS = 0.50  # above the hips


def colors() -> dict[str, bpy.types.Material]:
    return {
        "skin": surface("skin", (0.66, 0.36, 0.23), 0.5, softness=0.25, relief=0.05, grain=60),
        "lips": surface("lips", (0.38, 0.12, 0.08), 0.5),
        "dark": surface("dark", (0.015, 0.008, 0.006), 0.25),
        "white": surface("eye", (0.82, 0.78, 0.72), 0.2),
        "gray_hair": surface("gray_hair", (0.23, 0.18, 0.14), 0.7, relief=0.5, grain=90),
        "toga": surface("toga", (0.74, 0.66, 0.54), 0.95, relief=0.25, grain=140, variation=0.06),
        "tunic": surface("tunic", (0.60, 0.50, 0.38), 0.95, relief=0.25, grain=140),
        "stripe": surface("stripe", (0.20, 0.025, 0.055), 0.9, relief=0.2, grain=140),
        "red_cloth": surface("red_cloth", (0.36, 0.022, 0.018), 0.92, relief=0.25, grain=140),
        "nail": surface("nail", (0.72, 0.46, 0.34), 0.3),
        "leather": surface("leather", (0.17, 0.065, 0.025), 0.6, relief=0.12, grain=70),
        "steel": surface("steel", (0.52, 0.51, 0.50), 0.32, 1.0, relief=0.06, grain=30),
        "brass": surface("brass", (0.80, 0.47, 0.14), 0.3, 1.0, relief=0.05, grain=30),
        "crest": surface("crest", (0.45, 0.025, 0.02), 0.95, relief=0.9, grain=60),
    }


# --- People -----------------------------------------------------------------------------------


def _melt(thing: bpy.types.Object, size: float) -> None:
    """Joins the parts of a body into one smooth skin."""
    melt = thing.modifiers.new("melt", "REMESH")
    melt.mode, melt.voxel_size, melt.use_smooth_shade = "VOXEL", size, True
    smooth = thing.modifiers.new("smooth", "SMOOTH")
    smooth.factor, smooth.iterations = 0.6, 5


def _head(joint, c, hair) -> dict[str, bpy.types.Object]:
    """The head, with a face that can look afraid or stern."""
    s = Shape("head")
    s.limb((0, 0.01, -0.07), (0, 0.005, 0.06), 0.062, c["skin"])
    s.ball((0, 0, 0.2), (0.158, 0.165, 0.18), c["skin"], detail=40)
    s.ball((0, -0.045, 0.115), (0.112, 0.105, 0.085), c["skin"], detail=32)  # jaw
    s.ball((0, -0.172, 0.178), (0.026, 0.036, 0.034), c["skin"])  # nose
    s.limb((0, -0.155, 0.225), (0, -0.176, 0.185), 0.015, c["skin"], 0.02)
    for side in (-1, 1):
        s.ball((side * 0.158, 0.005, 0.185), (0.02, 0.034, 0.045), c["skin"], (0, 0, side * 20))
    _melt(s.item(joint), 0.006)
    s = Shape("eyes")
    for side in (-1, 1):
        s.ball((side * 0.062, -0.137, 0.212), (0.037, 0.026, 0.037), c["white"])
    s.item(joint)
    if hair:
        h = Shape("hair")
        h.ball((0, 0.032, 0.235), (0.17, 0.165, 0.165), c[hair], (-14, 0, 0), detail=36)
        for row, (count, high, spread, size) in enumerate(
            ((9, 0.318, 62, 0.036), (11, 0.365, 72, 0.04), (9, 0.395, 80, 0.042))
        ):
            for i in range(count):
                a = math.radians(-90 + spread * (2 * i / (count - 1) - 1))
                reach = 0.148 - 0.028 * row
                spot = (reach * math.cos(a), 0.01 + reach * math.sin(a), high - 0.012 * (i % 2))
                h.ball(spot, (size, size * 0.8, size), c[hair], (0, 0, 25 * (i % 3)), detail=12)
        for side in (-1, 1):
            for i in range(3):
                h.ball((side * 0.158, 0.02 + 0.03 * i, 0.27 - 0.03 * i), 0.034, c[hair], detail=12)
        h.item(joint)

    parts = {}
    for side, name in ((-1, "r"), (1, "l")):
        pupil = put(None, (side * 0.062, -0.137, 0.212), joint)
        p = Shape("pupil")
        p.ball((0, -0.0225, 0), (0.019, 0.008, 0.021), c["dark"])
        p.ball((-0.007, -0.0305, 0.008), 0.0045, c["white"], detail=8)
        p.item(pupil)
        parts[f"pupil_{name}"] = pupil
        lid = Shape("lid")
        lid.ball((0, 0, 0), (0.0395, 0.029, 0.0395), c["skin"])
        cut = [v for v in lid.bm.verts if v.co.z < 0.012]
        for vert in cut:
            lid.bm.verts.remove(vert)
        parts[f"lid_{name}"] = lid.item(joint, (side * 0.062, -0.137, 0.212))
        brow = Shape("brow")
        brow.limb((-0.032, 0, 0), (0.032, 0, 0), 0.0105, c[hair or "gray_hair"], sides=10)
        parts[f"brow_{name}"] = brow.item(joint, (side * 0.064, -0.158, 0.268))
    mouth = Shape("mouth")
    mouth.ball((0, 0, 0), (0.034, 0.012, 0.0095), c["lips"])
    mouth.ball((0, -0.005, 0), (0.026, 0.01, 0.005), c["dark"])
    parts["mouth"] = mouth.item(joint, (0, -0.143, 0.096))
    return parts


def _arm(shoulder, side: int, name: str, c, sleeve, joints) -> None:
    upper = put(None, (side * 0.2, 0, SHOULDERS - 0.03), shoulder)
    s = Shape("upper_arm")
    s.limb((0, 0, 0), (0, 0, -0.25), 0.055, c["skin"], 0.044)
    s.turned(
        [(0.02, 0.075), (0.066, 0.05), (0.082, 0.0), (0.082, -0.1), (0.088, -0.165), (0.07, -0.16)],
        c[sleeve],
        flutes=9,
        depth=0.1,
        sides=54,
    )
    s.item(upper)
    fore = put(None, (0, 0, -0.25), upper)
    s = Shape("forearm")
    s.limb((0, 0, 0), (0, 0, -0.2), 0.044, c["skin"], 0.033)
    s.ball((0, 0, -0.262), (0.024, 0.042, 0.05), c["skin"])  # palm
    s.limb((0, -0.032, -0.235), (0, -0.068, -0.275), 0.0145, c["skin"], 0.012)  # thumb
    _melt(s.item(fore), 0.005)
    # The fingers bend together, inward.
    grip = put(None, (0, 0, -0.298), fore)
    s = Shape("fingers")
    for i in range(4):
        y = -0.031 + 0.021 * i
        reach = (0.052, 0.062, 0.058, 0.044)[i]
        bend = (-side * 0.012, y, -reach * 0.55)
        s.limb((0, y, 0), bend, 0.0125, c["skin"], sides=12)
        s.limb(bend, (-side * 0.026, y, -reach), 0.012, c["skin"], 0.01, sides=12)
    fingers = put(None, (0, 0, 0), grip)
    fingers.rotation_euler = (0, 0, math.radians(90 * side))  # palms look inward
    turned = s.item(fingers)
    turned.rotation_euler = (0, 0, math.radians(-90 * side))
    joints |= {f"upper_{name}": upper, f"fore_{name}": fore, f"grip_{name}": grip}


def _leg(hips, side: int, name: str, c, boot: bool, joints) -> None:
    thigh = put(None, (side * 0.092, 0, 0), hips)
    s = Shape("thigh")
    s.limb((0, 0, 0), (0, 0, -THIGH), 0.078, c["skin"], 0.056)
    s.item(thigh)
    shin = put(None, (0, 0, -THIGH), thigh)
    s = Shape("shin")
    s.limb((0, 0, 0), (0, 0.004, -SHIN + 0.02), 0.054, c["skin"], 0.036)
    s.ball((0, 0.022, -0.12), (0.045, 0.045, 0.1), c["skin"])  # calf
    s.item(shin)
    foot = put(None, (0, 0, -SHIN), shin)
    s = Shape("foot")
    floor = -(HIPS - THIGH - SHIN)
    s.ball((0, 0.02, floor + 0.042), (0.04, 0.046, 0.034), c["skin"])  # heel
    for ankle in (-1, 1):
        s.ball((ankle * 0.032, 0.008, 0.004), (0.012, 0.015, 0.015), c["skin"], detail=14)
    s.limb((0, 0.012, 0.0), (0, -0.105, floor + 0.045), 0.04, c["skin"], 0.031)
    s.ball((0, -0.098, floor + 0.036), (0.05, 0.06, 0.024), c["skin"])
    for i in range(5):  # toes, from the big one outward
        big = i == 0
        x = -side * 0.033 + side * 0.0172 * i + (0 if big else side * 0.004)
        y = -0.17 + 0.0036 * i * i
        r = 0.0195 if big else 0.015 - 0.001 * i
        s.limb((x, y + 0.035, floor + 0.032), (x, y, floor + 0.013 + r), r, c["skin"], sides=12)
        s.ball((x, y - r * 0.55, floor + 0.02 + r), (r * 0.62, r * 0.6, r * 0.35), c["nail"])
    outline = []
    for i in range(28):  # sole
        a = 2 * math.pi * i / 28
        wide = 0.047 + 0.013 * (0.5 - 0.5 * math.sin(a))
        outline.append((wide * math.cos(a), -0.06 + 0.138 * math.sin(a)))
    rings = [
        [s.bm.verts.new((x * k, -0.055 + (y + 0.055) * k, floor + z)) for x, y in outline]
        for k, z in ((0.97, 0.0), (1.0, 0.005), (1.0, 0.017), (0.97, 0.021))
    ]
    for low, high in zip(rings, rings[1:], strict=False):
        for i in range(28):
            s.bm.faces.new((low[i], low[(i + 1) % 28], high[(i + 1) % 28], high[i]))
    s.bm.faces.new(list(reversed(rings[0])))
    s.bm.faces.new(rings[-1])
    s._finish([v for ring in rings for v in ring], c["leather"])
    for y, high, wide in ((-0.103, 0.072, 0.056), (-0.07, 0.086, 0.052), (-0.036, 0.107, 0.047)):
        arch = []
        for i in range(13):
            a = math.pi * i / 12
            top = math.sin(a) ** 0.7
            arch.append((wide * math.cos(a), y - 0.012 * top, floor + 0.014 + (high - 0.014) * top))
        s.cord(arch, 0.0095, c["leather"], flat=0.55)
    s.cord(
        [(-side * 0.012, -0.14, floor + 0.045), (0, -0.075, floor + 0.088), (0, -0.03, 0.05)],
        0.0085,
        c["leather"],
    )
    levels = (0.028, 0.075, 0.125) if boot else (0.028,)
    for z in levels:
        r = 0.037 + 0.06 * z
        ring = [
            (r * math.cos(a), 0.004 + r * math.sin(a), z)
            for a in (2 * math.pi * i / 20 for i in range(20))
        ]
        s.cord(ring, 0.0095, c["leather"], closed=True, flat=0.6)
    s.item(foot)
    joints |= {f"thigh_{name}": thigh, f"shin_{name}": shin, f"foot_{name}": foot}


def _body(name: str):
    root = put(None, name=name)
    hips = put(None, (0, 0, HIPS), root)
    spine = put(None, (0, 0, 0.05), hips)
    head = put(None, (0, -0.005, SHOULDERS + 0.045), spine)
    return root, {"hips": hips, "spine": spine, "head": head}


def _person_focus() -> dict[str, tuple[str, tuple[float, float, float]]]:
    return {
        "face": ("head", (0, -0.1, 0.17)),
        "body": ("spine", (0, 0, 0.32)),
        "hand": ("fore_r", (0, 0, -0.27)),
        "feet": ("root", (0, -0.06, 0.16)),
    }


def roman_man(name: str) -> Actor:
    c = colors()
    root, joints = _body(name)
    s = Shape("skirt")  # the toga around the legs
    s.turned(
        [(0.15, 0.1), (0.182, 0.0), (0.2, -0.2), (0.222, -0.42), (0.24, -0.585), (0.225, -0.58)],
        c["toga"],
        oval=0.82,
        sides=132,
        flutes=22,
        depth=0.09,
    )
    s.cord(_oval(0.236, 0.194, -0.555, 60), 0.012, c["stripe"], closed=True, flat=0.35)
    s.item(joints["hips"])
    s = Shape("chest")
    s.turned(
        [(0.165, -0.05), (0.178, 0.1), (0.198, 0.3), (0.2, 0.41), (0.165, 0.5), (0.07, 0.56)],
        c["tunic"],
        oval=0.72,
        sides=48,
    )
    # The toga: folds from the left shoulder to the right hip, and around the back.
    for i in range(7):
        shift = (i - 3) * 0.03
        points = []
        for k in range(48):
            a = 2 * math.pi * k / 48
            x, y = (0.212 + 0.006 * (i % 2)) * math.cos(a), 0.166 * math.sin(a)
            z = 0.27 + shift + 1.05 * x + 0.012 * math.sin(3 * a + i)
            points.append((x, y - 0.004, z))
        s.cord(points, 0.027, c["toga"], closed=True, flat=0.62)
    s.cord(
        [(0.13, -0.13, 0.46), (0.15, -0.17, 0.25), (0.13, -0.172, 0.0), (0.12, -0.185, -0.22)],
        [0.035, 0.045, 0.05, 0.03],
        c["toga"],
        flat=0.5,
    )
    s.ball((0.17, 0, 0.45), (0.08, 0.12, 0.05), c["toga"], (0, 32, 0))
    s.item(joints["spine"])
    joints |= _head(joints["head"], c, "gray_hair")
    for side, letter in ((1, "l"), (-1, "r")):
        _arm(joints["spine"], side, letter, c, "toga" if side > 0 else "tunic", joints)
        _leg(joints["hips"], side, letter, c, False, joints)
    joints["root"] = root
    return Actor(root, joints, 1.75, _person_focus(), show_face)


def _oval(rx: float, ry: float, z: float, count: int):
    angles = (2 * math.pi * i / count for i in range(count))
    return [(rx * math.cos(a), ry * math.sin(a), z) for a in angles]


def roman_soldier(name: str) -> Actor:
    c = colors()
    root, joints = _body(name)
    s = Shape("skirt")
    s.turned(
        [(0.155, 0.08), (0.18, 0.0), (0.205, -0.17), (0.222, -0.31), (0.205, -0.305)],
        c["red_cloth"],
        oval=0.84,
        sides=108,
        flutes=18,
        depth=0.1,
    )
    for i in range(16):  # leather strips under the belt
        a = 2 * math.pi * i / 16
        x, y = math.cos(a), math.sin(a) * 0.86
        turn = (0, 0, math.degrees(math.atan2(y, x)) + 90)
        s.box((0.212 * x, 0.212 * y, -0.1), (0.05, 0.014, 0.2), c["leather"], 0.006, turn)
        s.ball((0.222 * x, 0.222 * y, -0.165), 0.0125, c["brass"], detail=10)
    s.item(joints["hips"])
    s = Shape("armor")
    s.turned(
        [(0.17, -0.06), (0.18, 0.1), (0.205, 0.3), (0.2, 0.42), (0.15, 0.51), (0.07, 0.55)],
        c["red_cloth"],
        oval=0.76,
        sides=40,
    )
    for i in range(5):  # metal bands
        z = 0.03 + 0.068 * i
        r = 0.196 + 0.022 * i / 4
        profile = [
            (r - 0.012, z),
            (r + 0.006, z + 0.006),
            (r + 0.006, z + 0.058),
            (r - 0.012, z + 0.07),
        ]
        s.turned(profile, c["steel"], oval=0.8, sides=48)
        s.ball((0, -r * 0.8 - 0.004, z + 0.034), (0.02, 0.008, 0.014), c["brass"], detail=12)
    s.turned(
        [(0.2, 0.36), (0.222, 0.375), (0.215, 0.44), (0.165, 0.505), (0.1, 0.53), (0.095, 0.52)],
        c["steel"],
        oval=0.8,
        sides=48,
    )
    for side in (-1, 1):
        for i in range(3):  # shoulder guards
            s.ball(
                (side * (0.165 + 0.042 * i), 0, 0.5 - 0.028 * i),
                (0.062, 0.115 - 0.008 * i, 0.034),
                c["steel"],
                (0, side * (24 + 16 * i), 0),
                detail=24,
            )
        s.limb((side * 0.07, -0.158, 0.39), (side * 0.07, -0.15, 0.45), 0.014, c["brass"], sides=10)
    s.turned(
        [(0.176, -0.025), (0.196, -0.02), (0.196, 0.025), (0.176, 0.03)], c["leather"], oval=0.82
    )
    for i in range(7):
        a = math.radians(-90 + 20 * (i - 3))
        s.box(
            (0.197 * math.cos(a), 0.162 * math.sin(a), 0.002),
            (0.036, 0.012, 0.036),
            c["brass"],
            0.004,
            (0, 0, math.degrees(a) + 90),
        )
    # The sword stays in its sheath, on the right side.
    s.box((-0.225, 0.02, -0.16), (0.022, 0.06, 0.34), c["leather"], 0.008, (6, 0, 0))
    s.box((-0.225, 0.036, -0.325), (0.028, 0.068, 0.03), c["brass"], 0.006, (6, 0, 0))
    s.box((-0.225, 0.0, 0.018), (0.034, 0.1, 0.022), c["brass"], 0.008, (6, 0, 0))
    s.limb((-0.225, -0.002, 0.03), (-0.225, -0.012, 0.1), 0.015, c["tunic"], sides=12)
    s.ball((-0.225, -0.015, 0.12), 0.024, c["brass"], detail=16)
    s.item(joints["spine"])

    cloak = Shape("cloak")
    rows = []
    for i in range(22):
        t = i / 21
        row = []
        for k in range(49):
            u = 2 * k / 48 - 1
            wide = 0.215 + 0.075 * t
            fold = 0.018 * (0.25 + t) * math.cos(9 * math.pi * u)
            x = wide * math.sin(1.45 * u)
            y = 0.05 + (0.125 + 0.08 * t) * math.cos(1.45 * u) + fold + 0.03 * t
            row.append((x, y, 0.52 - 0.95 * t - 0.03 * u * u))
        rows.append(row)
    cloak.sheet(rows, c["red_cloth"])
    joints["cloak"] = cloak.item(joints["spine"], thickness=0.012)
    s = Shape("scarf")
    for i in range(3):
        s.cord(
            [
                (x, y - 0.01, z + 0.1 * abs(y))
                for x, y, z in _oval(0.115 + 0.018 * i, 0.1 + 0.018 * i, 0.55 - 0.024 * i, 28)
            ],
            0.026,
            c["red_cloth"],
            closed=True,
        )
    s.item(joints["spine"])

    joints |= _head(joints["head"], c, None)
    helmet = Shape("helmet")
    helmet.ball((0, 0.012, 0.232), (0.183, 0.193, 0.195), c["steel"], (-6, 0, 0), detail=48)
    for vert in [v for v in helmet.bm.verts if v.co.z < 0.238]:
        helmet.bm.verts.remove(vert)
    helmet.cord(
        [(x, y + 0.012, 0.243) for x, y, _ in _oval(0.184, 0.194, 0, 40)],
        0.012,
        c["brass"],
        closed=True,
    )
    brim = [
        (0.19 * math.sin(a), 0.01 - 0.207 * math.cos(a), 0.288)
        for a in (math.radians(-70 + 10 * i) for i in range(15))
    ]
    helmet.cord(brim, 0.014, c["brass"], flat=1.3)
    for i in range(10):  # neck guard
        a0 = 0.188 + 0.009 * i
        guard = [
            (a0 * math.sin(a), 0.0 + a0 * math.cos(a), 0.23 - 0.013 * i)
            for a in (math.radians(-68 + 8.5 * k) for k in range(17))
        ]
        helmet.cord(guard, 0.014, c["steel"])
    for side in (-1, 1):  # cheek guards
        helmet.ball(
            (side * 0.147, -0.062, 0.142), (0.016, 0.052, 0.088), c["steel"], (10, 0, side * 24)
        )
        helmet.ball((side * 0.163, -0.066, 0.15), 0.013, c["brass"], detail=12)
    ridge = [
        (0, 0.012 + 0.2 * math.sin(a), 0.235 + 0.2 * math.cos(a))
        for a in (math.radians(-58 + 8 * i) for i in range(18))
    ]
    helmet.cord(ridge, 0.015, c["brass"])
    for i in range(30):  # crest
        a = math.radians(-56 + 4.4 * i)
        base = Vector((0, 0.012 + 0.205 * math.sin(a), 0.235 + 0.205 * math.cos(a)))
        out = Vector((0, math.sin(a), math.cos(a)))
        tip = base + out * (0.105 + 0.012 * math.sin(i * 1.9))
        helmet.limb(base, tip, 0.017, c["crest"], 0.021, sides=10)
    helmet.item(joints["head"])
    for side, letter in ((1, "l"), (-1, "r")):
        _arm(joints["spine"], side, letter, c, "red_cloth", joints)
        _leg(joints["hips"], side, letter, c, True, joints)
    joints["root"] = root
    return Actor(root, joints, 1.95, _person_focus(), show_face)


# --- Things -----------------------------------------------------------------------------------

CURTAIN_WIDTH, CURTAIN_TOP, CURTAIN_BOTTOM = 1.95, 2.52, 0.17
HOLD = (0.24, 1.22)  # meters; where a hand takes the curtain, across and up


def curtain(name: str) -> Actor:
    c = colors()
    root = put(None, name=name)
    cloth = surface(
        "curtain_cloth", (0.30, 0.012, 0.014), 0.88, relief=0.3, grain=120, variation=0.12
    )
    columns, rows = 220, 46

    def point(k: float, i: float, breath=0.0, wave=0.0, opened=0.0, held=0.0):
        u, t = k / columns, i / rows
        full = (u - 0.5) * CURTAIN_WIDTH
        x = (
            full * (1 - opened)
            + (CURTAIN_WIDTH / 2 - 0.02 - 0.34 * (1 - u) * (1 - 0.35 * math.sin(math.pi * t)))
            * opened
        )
        deep = 0.034 + 0.012 * t + 0.05 * opened
        fold = math.cos(2 * math.pi * 11 * u + 0.6 * math.sin(5 * u + 2.4 * t))
        y = (
            deep * fold
            - 0.05
            * breath
            * math.exp(-((full / 0.3) ** 2))
            * math.sin(math.pi * min(1, t * 1.1)) ** 2
        )
        y += 0.05 * wave * t * t * math.sin(5 * u + 1)
        z = (
            CURTAIN_TOP
            + (CURTAIN_BOTTOM - CURTAIN_TOP) * t
            + 0.012 * math.cos(4 * math.pi * 11 * u) * t
        )
        if held:  # a hand gathers the cloth, and draws it a little
            across, down = full - HOLD[0], z - HOLD[1]
            near = math.exp(-((across / 0.17) ** 2) - (down / (0.16 if down > 0 else 0.34)) ** 2)
            x -= across * 0.86 * near * held
            y -= (0.075 * math.exp(-((across / 0.1) ** 2)) + 0.4 * y) * near * held
        return (x, y, z)

    s = Shape("curtain")
    s.sheet([[point(k, i) for k in range(columns + 1)] for i in range(rows + 1)], cloth)
    s.materials.append(c["brass"])
    s.bm.faces.ensure_lookup_table()
    for face in s.bm.faces:  # a golden border near the bottom
        if CURTAIN_BOTTOM + 0.045 < face.calc_center_median().z < CURTAIN_BOTTOM + 0.15:
            face.material_index = 1
    sheet = s.item(root, thickness=0.009)
    sheet.shape_key_add(name="Basis")
    for key in ("breath", "wave", "open", "held"):
        block = sheet.shape_key_add(name=key)
        block.slider_min = -1
        block.value = 0
        change = {"opened" if key == "open" else key: 1.0}
        for i in range(rows + 1):
            for k in range(columns + 1):
                block.data[i * (columns + 1) + k].co = point(k, i, **change)
    rail = Shape("rail")
    rail.limb((-1.12, 0, 2.58), (1.12, 0, 2.58), 0.024, c["brass"])
    for side in (-1, 1):
        rail.ball((side * 1.15, 0, 2.58), 0.05, c["brass"])
    rail.item(root)
    joints = {"root": root, "curtain": sheet}
    focus = {"feet": ("root", (0, -0.05, 0.2)), "body": ("root", (0, 0, 0.9))}
    actor = Actor(root, joints, 2.5, focus | {"face": focus["body"], "hand": focus["body"]})
    where = (HOLD[0] / CURTAIN_WIDTH + 0.5) * columns
    row = (HOLD[1] - CURTAIN_TOP) / (CURTAIN_BOTTOM - CURTAIN_TOP) * rows

    def hold(pose):
        """The right hand of someone in front, closing on a fold."""
        still = Vector(point(where, row))
        spot = still.copy()
        for key in ("breath", "wave", "open", "held"):
            change = {"opened" if key == "open" else key: 1.0}
            spot += (Vector(point(where, row, **change)) - still) * pose.get(f"curtain.{key}", 0)
        # Before it closes, the hand is just in front of the cloth.
        spot.y -= 0.02 * (1 - pose.get("curtain.held", 0))
        return spot, Vector((-0.35, 1, 0)), Vector((-0.6, 0.1, 0.85))

    actor.hold = hold
    return actor


def oil_lamp(name: str) -> Actor:
    c = colors()
    root = put(None, name=name)
    s = Shape("lamp")
    for i in range(3):
        a = 2 * math.pi * i / 3 + 0.5
        foot = (0.17 * math.cos(a), 0.17 * math.sin(a), 0.02)
        s.cord(
            [foot, (0.09 * math.cos(a), 0.09 * math.sin(a), 0.07), (0, 0, 0.13)],
            [0.02, 0.016, 0.02],
            c["brass"],
        )
        s.ball(foot, 0.026, c["brass"], detail=14)
    s.limb((0, 0, 0.1), (0, 0, 1.02), 0.017, c["brass"], 0.013)
    s.ball((0, 0, 0.55), (0.03, 0.03, 0.045), c["brass"])
    s.turned([(0.02, 1.0), (0.12, 1.035), (0.125, 1.05), (0.02, 1.045)], c["brass"])
    s.turned(
        [(0.045, 1.05), (0.085, 1.075), (0.08, 1.11), (0.03, 1.125), (0.012, 1.13)], c["brass"]
    )
    s.limb((0, -0.06, 1.085), (0, -0.145, 1.105), 0.026, c["brass"], 0.02)
    s.cord(
        [(0, 0.07, 1.08), (0, 0.13, 1.12), (0, 0.11, 1.16), (0, 0.055, 1.12)], 0.0095, c["brass"]
    )
    s.item(root)
    flame = put(None, (0, -0.15, 1.125), root)
    fire = surface("fire", (1.0, 0.33, 0.05), glow=22)
    f = Shape("flame")
    f.turned(
        [
            (0.002, -0.004),
            (0.012, 0.004),
            (0.0165, 0.02),
            (0.011, 0.045),
            (0.004, 0.066),
            (0.001, 0.078),
        ],
        fire,
        sides=16,
    )
    core = f.item(flame)
    light = lamp("POINT", (0, -0.02, 0.05), (0, 0, 0), (1.0, 0.42, 0.13), 14, shadow_soft_size=0.03)
    light.parent = flame
    joints = {"root": root, "flame": flame, "flame_light": light, "flame_core": core}
    focus = ("root", (0, -0.05, 1.05))
    return Actor(
        root,
        joints,
        1.2,
        {
            "face": focus,
            "hand": focus,
            "body": ("root", (0, 0, 0.7)),
            "feet": ("root", (0, 0, 0.1)),
        },
    )


def laurel_wreath(name: str) -> Actor:
    root = put(None, name=name)
    gold = surface("gold", (0.92, 0.55, 0.13), 0.24, 1.0, relief=0.04, grain=40)
    tilt = put(None, (0, 0, 0), root)
    spin = put(None, (0, 0, 0), tilt)
    s = Shape("wreath")
    ring = [
        (RADIUS * 0.86 * math.cos(a), 0, RADIUS * 0.86 * math.sin(a))
        for a in (math.radians(-250 + 320 * i / 40) for i in range(41))
    ]
    s.cord(ring, 0.0055, gold)
    for side in (-1, 1):
        for i in range(13):
            a = math.radians(-90 + side * (24 + 12 * i))
            for lean in (-1, 0, 1):
                along = a + side * math.radians(90 - 34 * lean)
                base = Vector(
                    (RADIUS * 0.86 * math.cos(a), 0.006 * lean, RADIUS * 0.86 * math.sin(a))
                )
                way = Vector(
                    (math.cos(along), 0.32 * lean + 0.12 * (i % 2), math.sin(along))
                ).normalized()
                _leaf(s, base, way, 0.056 - 0.0012 * i, gold)
            if i % 3 == 1:
                s.ball(
                    (RADIUS * 0.8 * math.cos(a), -0.012, RADIUS * 0.8 * math.sin(a)),
                    0.0085,
                    gold,
                    detail=12,
                )
    s.item(spin)
    focus = ("root", (0, 0, 0.07))
    return Actor(
        root,
        {"root": root, "tilt": tilt, "spin": spin},
        0.3,
        dict.fromkeys(("face", "hand", "body", "feet"), focus),
    )


def _leaf(s: Shape, base: Vector, way: Vector, length: float, material) -> None:
    turn = way.to_track_quat("Z", "Y").to_matrix().to_4x4()
    matrix = Matrix.Translation(base) @ turn
    s.turned(
        [
            (0.0008, 0),
            (0.007, length * 0.25),
            (0.0088, length * 0.5),
            (0.005, length * 0.8),
            (0.0006, length),
        ],
        material,
        oval=0.28,
        matrix=matrix,
        sides=10,
    )


MODELS = {
    "roman_man": roman_man,
    "roman_soldier": roman_soldier,
    "curtain": curtain,
    "oil_lamp": oil_lamp,
    "laurel_wreath": laurel_wreath,
}


def show_face(actor: Actor, pose: dict[str, float]) -> dict[str, float]:
    """Turns a feeling into movements of the brows, the eyes and the mouth."""
    afraid, stern = pose.pop("face.afraid", 0.0), pose.pop("face.stern", 0.0)
    look, down = pose.pop("face.look", 0.0), pose.pop("face.down", 0.0)
    made = dict(pose)
    for name, side in (("l", 1), ("r", -1)):
        made[f"brow_{name}.ry"] = side * (20 * afraid - 17 * stern)
        made[f"brow_{name}.dz"] = 0.02 * afraid - 0.013 * stern
        made[f"lid_{name}.rx"] = -34 * afraid + 14 * stern
        made[f"pupil_{name}.rz"] = 22 * look
        made[f"pupil_{name}.rx"] = 24 * down
    made["mouth.sx"] = 1 - 0.42 * afraid
    made["mouth.sz"] = 1 + 1.7 * afraid
    return made
