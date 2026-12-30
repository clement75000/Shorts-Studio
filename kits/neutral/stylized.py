"""The people and things of the neutral kit, in the stylized look. Runs inside Blender.

The people are toys, with big heads. Nothing shows a time or a country. Each model is a
tree of joints that `moves.py` turns. Sizes are in meters, and models look toward -Y.
"""

import math

import bpy
from actors import Actor
from moves import THIGH
from shapes import Shape, put, surface

HIPS = 0.80
SHIN = 0.36
SHOULDERS = 0.50  # above the hips


def colors() -> dict[str, bpy.types.Material]:
    return {
        "skin": surface("skin", (0.50, 0.29, 0.19), 0.5, softness=0.25, relief=0.05, grain=60),
        "lips": surface("lips", (0.33, 0.12, 0.09), 0.5),
        "dark": surface("dark", (0.015, 0.008, 0.006), 0.25),
        "white": surface("eye", (0.82, 0.78, 0.72), 0.2),
        "hair": surface("hair", (0.06, 0.045, 0.035), 0.7, relief=0.5, grain=90),
        "sweater": surface("plain_sweater", (0.36, 0.36, 0.36), 0.95, relief=0.25, grain=140),
        "trousers": surface("plain_trousers", (0.13, 0.13, 0.135), 0.95, relief=0.25, grain=140),
        "shoe": surface("plain_shoe", (0.05, 0.05, 0.05), 0.5),
        "plain": surface("plain_thing", (0.42, 0.42, 0.42), 0.8, relief=0.05, grain=30),
        "stand": surface("plain_stand", (0.20, 0.20, 0.20), 0.8),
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
        brow.limb((-0.032, 0, 0), (0.032, 0, 0), 0.0105, c[hair], sides=10)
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


def _leg(hips, side: int, name: str, c, joints) -> None:
    thigh = put(None, (side * 0.092, 0, 0), hips)
    s = Shape("thigh")
    s.limb((0, 0, 0), (0, 0, -THIGH), 0.092, c["trousers"], 0.072)
    s.item(thigh)
    shin = put(None, (0, 0, -THIGH), thigh)
    s = Shape("shin")
    s.limb((0, 0, 0), (0, 0.004, -SHIN + 0.03), 0.072, c["trousers"], 0.062)
    s.item(shin)
    foot = put(None, (0, 0, -SHIN), shin)
    s = Shape("shoe")
    floor = -(HIPS - THIGH - SHIN)
    s.ball((0, 0.015, floor + 0.045), (0.05, 0.055, 0.045), c["shoe"])
    s.limb((0, 0.0, floor + 0.043), (0, -0.12, floor + 0.04), 0.043, c["shoe"], 0.04)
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


def person(name: str) -> Actor:
    c = colors()
    root, joints = _body(name)
    s = Shape("belly")
    s.ball((0, 0, 0.0), (0.17, 0.125, 0.12), c["trousers"])
    s.item(joints["hips"])
    s = Shape("chest")
    s.turned(
        [(0.165, -0.08), (0.178, 0.1), (0.198, 0.3), (0.2, 0.41), (0.165, 0.5), (0.07, 0.56)],
        c["sweater"],
        oval=0.72,
        sides=48,
    )
    s.item(joints["spine"])
    joints |= _head(joints["head"], c, "hair")
    for side, letter in ((1, "l"), (-1, "r")):
        _arm(joints["spine"], side, letter, c, "sweater", joints)
        _leg(joints["hips"], side, letter, c, joints)
    joints["root"] = root
    return Actor(root, joints, 1.75, _person_focus(), show_face)


# --- Things -----------------------------------------------------------------------------------


def small_thing(name: str) -> Actor:
    c = colors()
    root = put(None, name=name)
    s = Shape("stand")
    s.box((0, 0, 0.02), (0.36, 0.36, 0.04), c["stand"], 0.01)
    s.limb((0, 0, 0.03), (0, 0, 0.93), 0.022, c["stand"])
    s.box((0, 0, 0.94), (0.30, 0.30, 0.03), c["stand"], 0.01)
    s.item(root)
    thing = put(None, (0, 0, 0.955), root)
    s = Shape("small thing")
    s.box((0, 0, 0.125), (0.25, 0.25, 0.25), c["plain"], 0.02)
    s.item(thing)
    focus = ("thing", (0, 0, 0.12))
    places = {"face": focus, "hand": focus, "body": focus, "feet": ("root", (0, 0, 0.1))}
    actor = Actor(root, {"root": root, "thing": thing}, 1.2, places)
    actor.close = 0.6
    return actor


def large_thing(name: str) -> Actor:
    c = colors()
    root = put(None, name=name)
    thing = put(None, (0, 0, 0), root)
    s = Shape("large thing")
    s.box((0, 0, 0.9), (1.0, 1.0, 1.8), c["plain"], 0.03)
    s.item(thing)
    places = {
        "face": ("thing", (0, -0.5, 1.4)),
        "hand": ("thing", (0, -0.5, 1.1)),
        "body": ("thing", (0, -0.5, 0.9)),
        "feet": ("root", (0, -0.5, 0.1)),
    }
    return Actor(root, {"root": root, "thing": thing}, 1.8, places)


MODELS = {
    "man": person,
    "woman": person,
    "small_thing": small_thing,
    "large_thing": large_thing,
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
