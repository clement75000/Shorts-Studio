"""How the models of `kit.toml` move, as plain numbers. This file does not need Blender.

A pose is a dictionary such as {"thigh_l.rx": -30}: a joint, then what changes. `rx`, `ry` and `rz`
turn it in degrees, `dx`, `dy` and `dz` move it in meters, and any other name is a shape of the
model, from 0 to 1. Models look toward -Y. A positive `rx` leans forward or bends a leg backward;
a negative one lifts an arm or a leg forward.
"""

import math

Pose = dict[str, float]
THIGH = 0.38  # meters; the hips come down by this much when someone kneels
FASTEST = 1.9  # meters per second; a brisk walk
STEP = 0.62

# These happen once. If the next shot asks for the same action, it shows the end of it.
ONCE = {"fall_to_knees", "kneel", "pulled_open", "roll"}
# After these, the person stays down until an action that needs both feet.
KEEPS = {"fall_to_knees": "on_knees", "kneel": "on_one_knee"}
UPPER_BODY_ONLY = {"tremble", "look_around", "hide"}
# "hold" means that the person moves backward, facing where they come from.
TRAVELS = {"walk", "dragged_out", "pull"}


def ease(value: float) -> float:
    value = min(1.0, max(0.0, value))
    return value * value * (3 - 2 * value)


def between(one: Pose, two: Pose, part: float) -> Pose:
    names = one.keys() | two.keys()
    return {n: one.get(n, 0.0) * (1 - part) + two.get(n, 0.0) * part for n in names}


def shiver(t: float, seed: float = 0.0) -> float:
    """A nervous movement between -1 and 1, the same every time."""
    fast = math.sin(41 * t + seed) + math.sin(33.7 * t + 2.1 * seed)
    return 0.35 * fast + 0.3 * math.sin(23.3 * t + seed)


# --- People -----------------------------------------------------------------------------------

RELAXED: Pose = {
    "upper_l.ry": -9,
    "upper_r.ry": 9,
    "fore_l.rx": -14,
    "fore_r.rx": -14,
    "thigh_l.ry": -2,
    "thigh_r.ry": 2,
    "grip_l.rx": 14,
    "grip_r.rx": 14,
}
AFRAID: Pose = {"face.afraid": 1}
ON_KNEES: Pose = {
    "hips.dz": -THIGH,
    "shin_l.rx": 90,
    "shin_r.rx": 90,
    "foot_l.rx": 55,
    "foot_r.rx": 55,
}
ON_ONE_KNEE: Pose = {
    "hips.dz": -THIGH,
    "shin_r.rx": 90,
    "foot_r.rx": 55,
    "thigh_l.rx": -88,
    "shin_l.rx": 88,
}
DOWN = {"on_knees": ON_KNEES, "on_one_knee": ON_ONE_KNEE}


def breathe(t: float, _seconds: float) -> Pose:
    return RELAXED | {"spine.rx": 1.2 * math.sin(2 * t), "head.rx": -0.8 * math.sin(2 * t)}


def hide(t: float, _seconds: float) -> Pose:
    return AFRAID | {
        "spine.rx": -3 + 0.6 * math.sin(3.4 * t),
        "head.rx": 6,
        "head.rz": 5 * math.sin(0.9 * t) + shiver(t),
        "upper_l.rx": 10 + shiver(t, 1),
        "upper_r.rx": 10 + shiver(t, 2),
        "fore_l.rx": -134,
        "fore_r.rx": -134,
        "fore_l.rz": -40,
        "fore_r.rz": 40,
        "grip_l.rx": 55,
        "grip_r.rx": 55,
        "foot_l.rz": 7 + 1.5 * shiver(t * 0.6, 3),
        "foot_r.rz": -7,
        "foot_l.rx": -1.5 - 1.5 * shiver(t * 0.6, 5),  # the toes move a little
    }


def tremble(t: float, seconds: float) -> Pose:
    return hide(t, seconds) | {
        "spine.rx": 9 + 1.6 * shiver(t),
        "spine.ry": 1.2 * shiver(t, 4),
        "head.rx": -4 + 1.5 * shiver(t, 6),
        "head.rz": 2.5 * shiver(t, 8),
        "upper_l.rx": -6 + 3 * shiver(t, 1),
        "upper_r.rx": -6 + 3 * shiver(t, 2),
    }


def look_around(t: float, seconds: float) -> Pose:
    turn = 42 * math.sin(2 * math.pi * t / max(1.6, min(seconds, 2.6)))
    return hide(t, seconds) | {"head.rz": turn, "spine.rz": turn * 0.2, "face.look": turn / 42}


def step(distance: float, _t: float, _seconds: float) -> Pose:
    """One moment of a walk. It depends on the distance, so that the feet do not slide much."""
    phase = math.pi * distance / STEP
    swing = math.sin(phase)
    lift = abs(math.cos(phase))
    return RELAXED | {
        "hips.dz": -0.028 + 0.028 * lift,
        "hips.rz": 5 * swing,
        "spine.rx": 4,
        "spine.rz": -9 * swing,
        "thigh_l.rx": -27 * swing,
        "thigh_r.rx": 27 * swing,
        "shin_l.rx": 8 + 38 * max(0.0, math.cos(phase)),
        "shin_r.rx": 8 + 38 * max(0.0, -math.cos(phase)),
        "upper_l.rx": 24 * swing,
        "upper_r.rx": -24 * swing,
        "fore_l.rx": -26,
        "fore_r.rx": -26,
    }


def in_toga(made: Pose) -> Pose:
    """Smaller steps, so that the legs stay under the cloth."""
    legs = ("thigh", "shin")
    return {n: v * 0.5 if n.startswith(legs) else v for n, v in made.items()}


def dragged(distance: float, t: float, seconds: float) -> Pose:
    out = (
        in_toga(step(distance * 1.4, t, seconds))
        | AFRAID
        | {
            "spine.rx": 24,
            "head.rx": -20,
            "upper_l.rx": -70 + 6 * shiver(t),
            "upper_r.rx": -78,
            "fore_l.rx": -35,
            "fore_r.rx": -22,
        }
    )
    # The arms stay against the chest until the curtain is out of the way.
    return between(hide(t, seconds), out, ease(t / 0.35))


def fall_to_knees(t: float, seconds: float) -> Pose:
    down = ease(t / min(0.7, seconds * 0.5)) if seconds else 1
    hands = ease((t - 0.25) / min(0.7, seconds * 0.5)) if seconds else 1
    raised = {
        "upper_l.rx": -72 + 2 * shiver(t, 1),
        "upper_r.rx": -72 + 2 * shiver(t, 2),
        "upper_l.ry": -20,
        "upper_r.ry": 20,
        "upper_l.rz": 26,
        "upper_r.rz": -26,
        "fore_l.rx": -66,
        "fore_r.rx": -66,
        "spine.rx": 6 + shiver(t),
        "head.rx": -20,
        "grip_l.rx": 4,
        "grip_r.rx": 4,
    }
    legs = between({}, ON_KNEES, down)
    bend = math.sin(math.pi * down)  # knees go forward on the way down
    legs |= {"thigh_l.rx": -24 * bend, "thigh_r.rx": -24 * bend}
    return between(RELAXED, raised, hands) | legs | AFRAID


def notice(t: float, seconds: float) -> Pose:
    down = ease((t - 0.25) / min(0.6, seconds * 0.4))
    look = {"head.rx": 11 * down, "spine.rx": 7 * down, "face.stern": 1, "face.down": down}
    return breathe(t, seconds) | look


def lean_in(t: float, seconds: float) -> Pose:
    lean = ease(t / max(0.4, seconds * 0.7))
    return RELAXED | {
        "spine.rx": 20 * lean,
        "head.rx": 8 * lean,
        "head.rz": 8 * math.sin(1.5 * t),
        "thigh_l.rx": -10 * lean,
        "shin_l.rx": 14 * lean,
        "upper_r.rx": -22 * lean,
        "fore_r.rx": -45 * lean,
        "face.stern": 1,
    }


def grab(t: float, seconds: float) -> Pose:
    reach = ease(t / max(0.3, seconds * 0.45))
    hold = ease((t - seconds * 0.45) / max(0.15, seconds * 0.2))
    return RELAXED | {
        "hips.dy": -0.07 * reach,
        "thigh_l.rx": -16 * reach,
        "thigh_r.rx": 22 * reach,
        "foot_r.rx": -16 * reach,
        "spine.rx": 13 * reach,
        "spine.rz": 12 * reach,
        "upper_r.rx": -78 * reach,
        "upper_r.ry": 4,
        "fore_r.rx": -14 - 4 * reach + 6 * hold,
        "grip_r.rx": 8 + 74 * hold,
        "face.stern": 1,
    }


def pull(distance: float, t: float, seconds: float) -> Pose:
    return step(-distance, t, seconds) | {
        "spine.rx": -13,
        "head.rx": 8,
        "upper_l.rx": -70,
        "upper_r.rx": -76,
        "fore_l.rx": -30,
        "fore_r.rx": -24,
        "grip_l.rx": 80,
        "grip_r.rx": 80,
        "face.stern": 1,
    }


def kneel(t: float, seconds: float) -> Pose:
    down = ease(t / min(1.1, max(0.3, seconds * 0.45))) if seconds else 1
    honor = {
        "spine.rx": 12,
        "head.rx": 20,
        "upper_r.rx": -14,
        "upper_r.ry": 2,
        "fore_r.rx": -98,
        "fore_r.rz": 50,
        "grip_r.rx": 62,
        "upper_l.rx": -30,
        "fore_l.rx": -34,
    }
    return between(RELAXED, honor | ON_ONE_KNEE, down)


# --- Things -----------------------------------------------------------------------------------


def still(_t: float, _seconds: float) -> Pose:
    return {}


def sway(t: float, _seconds: float) -> Pose:
    return {
        "curtain.breath": 0.5 - 0.5 * math.cos(3.2 * t),
        "curtain.wave": 0.6 * math.sin(2.1 * t),
    }


def pulled_open(t: float, seconds: float) -> Pose:
    part = ease(t / min(0.36, max(0.2, seconds * 0.5))) if seconds else 1
    return {"curtain.open": part, "curtain.wave": math.sin(9 * t) * math.exp(-3 * t) * part}


def burn(t: float, _seconds: float) -> Pose:
    return {"flame.dz": 0.004 * shiver(t * 0.4), "flame.rx": 5 * shiver(t * 0.3, 2)}


def flicker(t: float, _seconds: float) -> Pose:
    low = max(0.0, math.sin(2.4 * t + 0.4)) ** 2
    return {"flame.small": 0.8 * low, "flame.rx": 14 * shiver(t * 0.5, 1)}


RADIUS = 0.13  # of the wreath
ROLL = 0.75  # meters


def roll(t: float, seconds: float) -> Pose:
    """Rolls on its edge, slows down, then tips over and settles."""
    part = min(1.0, t / (seconds * 0.55)) if seconds else 1
    done = 1 - (1 - part) ** 2
    after = max(0.0, t - seconds * 0.45) if seconds else 9
    tip = min(1.0, after / 0.5) ** 2
    bounce = 7 * abs(math.sin(9 * (after - 0.5))) * math.exp(-4 * (after - 0.5))
    lean = 90 * tip - (bounce if after > 0.5 else 0)
    upright = math.cos(math.radians(lean))
    return {
        "tilt.dx": -ROLL * (1 - done),
        "tilt.dz": RADIUS * upright + 0.02 * (1 - upright),
        "tilt.rx": lean,
        "spin.ry": math.degrees(ROLL * done / RADIUS),
    }


def lie(_t: float, _seconds: float) -> Pose:
    return roll(9, 0)


POSES = {
    "roman_man": {
        "stand": breathe,
        "hide": hide,
        "tremble": tremble,
        "look_around": look_around,
        "walk": lambda *moment: in_toga(step(*moment)),
        "dragged_out": dragged,
        "fall_to_knees": fall_to_knees,
    },
    "roman_soldier": {
        "stand": breathe,
        "walk": step,
        "notice": notice,
        "lean_in": lean_in,
        "grab": grab,
        "pull": pull,
        "kneel": kneel,
    },
    "curtain": {"still": still, "sway": sway, "pulled_open": pulled_open},
    "oil_lamp": {"burn": burn, "flicker": flicker},
    "laurel_wreath": {"lie": lie, "roll": roll},
}


def travel(length: float, t: float, seconds: float) -> tuple[float, float]:
    """How far someone has walked, and how far from the goal they are.

    If the way is too long for the shot, they start closer, so that nobody runs.
    """
    way = min(length, FASTEST * seconds)
    done = way * min(1.0, t / seconds) if seconds else way
    return done, way - done


def pose(model: str, action: str, t: float, seconds: float, before: str = "", far: float = 0.0):
    """The pose at one moment. `before` is the action of the shot before, `far` the way walked."""
    if action in TRAVELS:
        return POSES[model][action](far, t, seconds)
    if action in ONCE and before == action:
        return POSES[model][action](9.0, 0.0)
    made = POSES[model][action](t, seconds)
    if action in UPPER_BODY_ONLY and before in KEEPS:
        legs = ("hips", "thigh", "shin", "foot")
        made = {n: v for n, v in made.items() if not n.startswith(legs)} | DOWN[KEEPS[before]]
    return made


def last_state(earlier: list[str]) -> str:
    """The action that still shapes someone, from the actions of the earlier shots."""
    state = ""
    for action in earlier:
        if not (action in UPPER_BODY_ONLY and state in KEEPS):
            state = action
    return state
