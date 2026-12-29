"""How the models of `kit.toml` move, as plain numbers. This file does not need Blender.

A pose is a dictionary such as {"thigh_l.rx": -30}: a joint, then what changes. `rx`, `ry` and `rz`
turn it in degrees, `dx`, `dy` and `dz` move it in meters, and any other name is a shape of the
model, from 0 to 1. Models look toward -Y. A positive `rx` leans forward or bends a leg backward;
a negative one lifts an arm or a leg forward.

Two more things can be asked, and the stage works them out from where everyone really is:
- "reach_r.chest" (0 to 1) brings the right hand to a place that can be touched: one of the same
  person, "curtain" for another model of the shot, or "their_wrist_r" for the person they face.
- "on_curtain.held" changes something of that other model.
"""

import math

Pose = dict[str, float]
THIGH = 0.38  # meters; the hips come down by this much when someone kneels
FASTEST = 1.45  # meters per second; the walk of someone who is not in a hurry
STEP = 0.68

# These happen once. If the next shot asks for the same action, it shows the end of it.
ONCE = {"fall_to_knees", "kneel", "pulled_open", "roll"}
# After these, the person stays down until an action that needs both feet.
KEEPS = {"fall_to_knees": "on_knees", "kneel": "on_one_knee"}
UPPER_BODY_ONLY = {"tremble", "look_around", "hide"}
# "pull" means that the person moves backward, facing where they come from.
TRAVELS = {"walk", "dragged_out", "pull"}
OPENING = 0.45  # seconds, to throw a curtain open


def ease(value: float) -> float:
    value = min(1.0, max(0.0, value))
    return value * value * (3 - 2 * value)


def between(one: Pose, two: Pose, part: float) -> Pose:
    names = one.keys() | two.keys()
    return {n: one.get(n, 0.0) * (1 - part) + two.get(n, 0.0) * part for n in names}


def drift(t: float, seed: float = 0.0) -> float:
    """A slow, uneven movement between -1 and 1, the same every time. Nobody stands still."""
    slow = math.sin(1.7 * t + seed) + math.sin(2.9 * t + 2.1 * seed)
    return 0.35 * slow + 0.3 * math.sin(4.3 * t + 3.7 * seed)


# --- People -----------------------------------------------------------------------------------

RELAXED: Pose = {
    "upper_l.ry": -9,
    "upper_r.ry": 9,
    "fore_l.rx": -14,
    "fore_r.rx": -14,
    "thigh_l.ry": -2,
    "thigh_r.ry": 2,
    "grip_l.rx": 32,
    "grip_r.rx": 32,
}
ON_SWORD: Pose = {"reach_l.hilt": 1, "grip_l.rx": 62}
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
    return RELAXED | {
        "spine.rx": 1.1 * math.sin(1.9 * t),
        "spine.ry": 0.6 * drift(t * 0.5, 1),
        "head.rx": -0.8 * math.sin(1.9 * t),
        "head.rz": 1.5 * drift(t * 0.5, 2),
    }


def on_guard(t: float, seconds: float) -> Pose:
    return breathe(t, seconds) | ON_SWORD


def hide(t: float, _seconds: float) -> Pose:
    """Holds his breath: short breaths, high in the chest, and hands pressed together."""
    breath = math.sin(5.2 * t) + 0.3 * math.sin(2.3 * t + 1)
    return AFRAID | {
        "spine.rx": -2 + 0.8 * breath,
        "head.rx": 5 - 0.6 * breath + 0.8 * drift(t, 1),
        "head.rz": 5 * drift(t * 0.6, 2),
        "upper_l.rx": 4,
        "upper_r.rx": 4,
        "upper_l.ry": -6,
        "upper_r.ry": 6,
        "fore_l.rx": -118 + drift(t * 1.5, 4),
        "fore_r.rx": -118 + drift(t * 1.5, 5),
        "fore_l.rz": -40,
        "fore_r.rz": 40,
        "reach_r.chest": 1,
        "reach_l.hand_r": 1,
        "grip_l.rx": 34 + 3 * drift(t * 1.3, 6),
        "grip_r.rx": 62 + 3 * drift(t * 1.3, 7),
        "foot_l.rz": 7,
        "foot_r.rz": -7,
        "toe_l.rx": -5 - 5 * drift(t * 0.9, 3),  # the toes move a little
        "toe_r.rx": -2 - 2 * drift(t * 0.7, 8),
    }


def tremble(t: float, seconds: float) -> Pose:
    """Afraid: bent forward, small glances, and breath that shakes a little."""
    breath = math.sin(6.0 * t) + 0.35 * math.sin(2.7 * t + 1)
    return hide(t, seconds) | {
        "spine.rx": 9 + 1.3 * breath,
        "spine.ry": 0.8 * drift(t, 4),
        "head.rx": -4 - 0.9 * breath + 1.2 * drift(t, 6),
        "head.rz": 5 * drift(t * 0.8, 8),
        "head.ry": 1.5 * drift(t * 0.7, 9),
        "face.look": 0.5 * drift(t * 0.9, 3),
    }


def look_around(t: float, seconds: float) -> Pose:
    turn = 42 * math.sin(2 * math.pi * t / max(1.6, min(seconds, 2.6)))
    return hide(t, seconds) | {"head.rz": turn, "spine.rz": turn * 0.2, "face.look": turn / 42}


# --- Walking ---
# A foot is planted while the body passes over it: it lands on the heel, lies flat, then rolls on
# the ball of the foot. The angles of the leg are worked out from the path of the ankle.

LEG = 0.86  # meters, from the hip to the ankle; the thigh and the shin are about the same
ANKLE, HEEL, BALL = 0.08, 0.05, 0.13  # its height, and how far the heel and the ball are from it
STANCE = 0.6  # the part of a stride (two steps) during which a foot is on the floor
FLAT = 0.09  # the part after which the whole foot is on the floor


def ankle(phase: float, step: float) -> tuple[float, float, float, float]:
    """Where an ankle is, ahead of the hips and above the floor, and how the foot points.

    The last two are how much the toes point up, and how much they bend, in degrees.
    """
    size = min(1.0, abs(step) / STEP)
    lands, stride = 0.31 * step / STEP, 2 * step
    up = 17 * size
    push = 42 * size
    if phase < STANCE:
        ahead = lands - stride * phase
        if phase < FLAT:
            pitch = up * (1 - ease(phase / FLAT))
            turn = math.radians(pitch)
            back, high = HEEL * math.cos(turn) - ANKLE * math.sin(turn), HEEL * math.sin(turn)
            return ahead - HEEL + back, high + ANKLE * math.cos(turn), pitch, 0.0
        pitch = push * max(0.0, (phase - 0.3) / (STANCE - 0.3)) ** 2
        turn = math.radians(pitch)
        back = BALL * math.cos(turn) - ANKLE * math.sin(turn)
        high = BALL * math.sin(turn) + ANKLE * math.cos(turn)
        return ahead + BALL - back, high, -pitch, pitch
    part = (phase - STANCE) / (1 - STANCE)
    start, low, first, _ = ankle(STANCE - 1e-6, step)
    end, _, _, _ = ankle(0.0, step)
    _, last, _, _ = ankle(0.0, step)
    speed = -stride * (1 - STANCE) * 0.55  # it leaves and lands without a jolt
    a, b = part * part * (3 - 2 * part), part * (1 - part) ** 2 - part * part * (1 - part)
    ahead = start + (end - start) * a + speed * b
    high = low + (last - low) * ease(part) + 0.045 * size * math.sin(math.pi * part) ** 2
    pitch = first + (up - first) * ease(part / 0.85)
    return ahead, high, pitch, push * (1 - ease(part / 0.35))


def leg(side: str, phase: float, step: float, hips: float) -> Pose:
    ahead, high, pitch, bend = ankle(phase % 1.0, step)
    down = hips - high
    length = min(LEG * 0.9985, math.hypot(ahead, down))
    lean = math.degrees(math.atan2(ahead, down))
    knee = math.degrees(math.acos(length / LEG))
    return {
        f"thigh_{side}.rx": -(lean + knee),
        f"shin_{side}.rx": 2 * knee,
        f"foot_{side}.rx": -pitch + lean - knee,
        f"toe_{side}.rx": -bend,
    }


def walk(distance: float, step: float = STEP) -> Pose:
    """One moment of a walk. It depends on the distance, so a foot on the floor never slides."""
    phase = distance / (2 * step)
    size = min(1.0, step / STEP)
    turn = 2 * math.pi * phase
    hips = LEG + ANKLE - 0.032 - 0.010 * size * math.cos(2 * turn)
    forward = math.cos(turn - 0.25)  # 1 when the left leg is ahead
    aside = math.sin(turn + 0.35)  # 1 when the weight is on the left leg
    lift = 2.2 * size * math.sin(turn + 0.9)
    yaw = -5 * size * forward
    made = RELAXED | leg("l", phase, step, hips) | leg("r", phase + 0.5, step, hips)
    swing = 19 * size * math.cos(turn - 0.45)
    return made | {
        "hips.dz": hips - LEG - ANKLE,
        "hips.dx": 0.016 * aside,
        "hips.rz": yaw,
        "hips.ry": lift,
        "thigh_l.rz": -yaw,
        "thigh_r.rz": -yaw,
        "thigh_l.ry": -lift - 1.5 - 1.1 * aside,
        "thigh_r.ry": -lift + 1.5 - 1.1 * aside,
        "spine.rx": 2.5 + 0.8 * math.cos(2 * turn),
        "spine.ry": -lift * 1.2,
        "spine.rz": -yaw + 6 * size * math.cos(turn - 0.45),
        "head.rx": -1.5 - 0.6 * math.cos(2 * turn),
        "head.ry": lift * 0.2,
        "head.rz": -5 * size * math.cos(turn - 0.45),
        "upper_l.rx": 3 + swing,
        "upper_r.rx": 3 - swing,
        "fore_l.rx": -20 + 9 * math.cos(turn - 0.8),
        "fore_r.rx": -20 - 9 * math.cos(turn - 0.8),
        "grip_l.rx": 42,
        "grip_r.rx": 42,
    }


def march(distance: float, _t: float, _seconds: float) -> Pose:
    return walk(distance) | ON_SWORD


def in_toga(distance: float, _t: float, _seconds: float) -> Pose:
    """Smaller steps, so that the legs stay under the cloth."""
    return walk(distance, 0.44)


# --- Pulling someone out of a hiding place ---
# He throws the curtain open with one hand, takes the wrist with the other, then both move.


def hurry(seconds: float) -> float:
    """1, or less when the shot is too short for the usual time of a movement."""
    return min(1.0, seconds)


def dragged(distance: float, t: float, seconds: float) -> Pose:
    quick = hurry(seconds)
    out = (
        walk(distance, 0.40)
        | AFRAID
        | {
            "spine.rx": 19,
            "spine.rz": 22,  # the shoulder that is pulled goes first
            "head.rx": -16,
            "head.rz": -16,
            "upper_r.rx": -66,
            "upper_r.ry": 2,
            "fore_r.rx": -4,
            "upper_l.rx": -24 + 5 * drift(t * 1.4),
            "upper_l.ry": -26,
            "fore_l.rx": -62,
            "grip_l.rx": 8,
            "grip_r.rx": 18,
        }
    )
    # His hands stay on his chest until the curtain is out of the way.
    return between(hide(t, seconds), out, ease((t - 0.20 * quick) / (0.30 * quick)))


def pull(distance: float, t: float, seconds: float) -> Pose:
    quick = hurry(seconds)
    throw = ease(t / (0.30 * quick))
    let_go = 1 - ease((t - 0.16 * quick) / (0.24 * quick))
    take = ease((t - 0.18 * quick) / (0.26 * quick))
    back = ease((t - 0.30 * quick) / (0.4 * quick))
    return walk(-distance, 0.5) | {
        "hips.dy": -0.12 * (1 - back),
        "spine.rx": 19 - 16 * back,
        "spine.rz": (20 - 32 * throw) * (1 - back) - 18 * back,
        "head.rx": -4 + 10 * back,
        "head.rz": 8 * throw + 4 * back,
        "upper_l.rx": -30 - 38 * take,
        "upper_l.ry": -4,
        "fore_l.rx": -40 + 14 * take,
        "grip_l.rx": 10 + 62 * ease((take - 0.3) / 0.7),
        "reach_l.their_wrist_r": take,
        "upper_r.rx": -70 + 40 * back,
        "upper_r.ry": 10 + 26 * throw,
        "fore_r.rx": -22 - 20 * back,
        "grip_r.rx": 30 + 48 * let_go,
        "reach_r.curtain": let_go,
        "on_curtain.held": let_go,
        "face.stern": 1,
    }


def fall_to_knees(t: float, seconds: float) -> Pose:
    down = ease(t / min(0.7, seconds * 0.5)) if seconds else 1
    hands = ease((t - 0.15) / min(0.7, seconds * 0.5)) if seconds else 1
    raised = {
        "upper_l.rx": -62 + 1.5 * drift(t, 1),
        "upper_r.rx": -62 + 1.5 * drift(t, 2),
        "upper_l.ry": -16,
        "upper_r.ry": 16,
        "upper_l.rz": 20,
        "upper_r.rz": -20,
        "fore_l.rx": -72 + 1.5 * drift(t * 1.4, 3),
        "fore_r.rx": -72 + 1.5 * drift(t * 1.4, 4),
        "spine.rx": 6 + 1.2 * math.sin(6 * t),
        "head.rx": -20 - 0.8 * math.sin(6 * t),
        "head.rz": 3 * drift(t * 0.8, 5),
        "grip_l.rx": 12,
        "grip_r.rx": 12,
    }
    legs = between({}, ON_KNEES, down)
    bend = math.sin(math.pi * down)  # knees go forward on the way down
    legs |= {"thigh_l.rx": -24 * bend, "thigh_r.rx": -24 * bend}
    return between(RELAXED, raised, hands) | legs | AFRAID


def notice(t: float, seconds: float) -> Pose:
    down = ease((t - 0.25) / min(0.6, seconds * 0.4))
    look = {"head.rx": 11 * down, "spine.rx": 7 * down, "face.stern": 1, "face.down": down}
    return on_guard(t, seconds) | look


def lean_in(t: float, seconds: float) -> Pose:
    lean = ease(t / max(0.4, seconds * 0.7))
    return on_guard(t, seconds) | {
        "spine.rx": 20 * lean,
        "head.rx": 8 * lean,
        "head.rz": 6 * math.sin(1.5 * t),
        "thigh_l.rx": -10 * lean,
        "shin_l.rx": 14 * lean,
        "foot_l.rx": -4 * lean,
        "upper_r.rx": -14 * lean,
        "fore_r.rx": -14 - 34 * lean,
        "grip_r.rx": 26,
        "face.stern": 1,
    }


def grab(t: float, seconds: float) -> Pose:
    reach = ease(t / max(0.3, seconds * 0.45))
    close = ease((t - seconds * 0.38) / max(0.15, seconds * 0.22))
    tug = ease((t - seconds * 0.62) / max(0.2, seconds * 0.3))
    return on_guard(t, seconds) | {
        "hips.dy": -0.10 * reach,
        "thigh_l.rx": -24 * reach,
        "shin_l.rx": 18 * reach,
        "foot_l.rx": 6 * reach,
        "thigh_r.rx": 14 * reach,
        "foot_r.rx": -14 * reach,
        "spine.rx": 14 * reach - 3 * tug,
        "spine.rz": 16 * reach,
        "upper_r.rx": -72 * reach,
        "upper_r.ry": 4,
        "fore_r.rx": -14 - 16 * reach,
        "grip_r.rx": 12 + 66 * close,
        "reach_r.curtain": reach,
        "on_curtain.held": close,
        "face.stern": 1,
    }


def kneel(t: float, seconds: float) -> Pose:
    down = ease(t / min(1.1, max(0.3, seconds * 0.45))) if seconds else 1
    honor = {
        "spine.rx": 17 + 0.8 * math.sin(1.9 * t),
        "head.rx": 14,
        "upper_r.rx": -14,
        "upper_r.ry": 6,
        "fore_r.rx": -98,
        "fore_r.rz": 50,
        "grip_r.rx": 10,
        "reach_r.chest": 1,
        "upper_l.rx": -30,
        "upper_l.ry": -8,
        "fore_l.rx": -34,
        "grip_l.rx": 34,
        "reach_l.knee_l": 1,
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
    part = ease(t / (OPENING * hurry(seconds))) if seconds else 1
    return {"curtain.open": part, "curtain.wave": math.sin(9 * t) * math.exp(-3 * t) * part}


def burn(t: float, _seconds: float) -> Pose:
    return {"flame.dz": 0.004 * drift(t * 4), "flame.rx": 5 * drift(t * 3, 2)}


def flicker(t: float, _seconds: float) -> Pose:
    low = max(0.0, math.sin(2.4 * t + 0.4)) ** 2
    return {"flame.small": 0.8 * low, "flame.rx": 14 * drift(t * 4, 1)}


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
        "walk": in_toga,
        "dragged_out": dragged,
        "fall_to_knees": fall_to_knees,
    },
    "roman_soldier": {
        "stand": on_guard,
        "walk": march,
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


def travel(length: float, t: float, seconds: float, action: str = "") -> tuple[float, float]:
    """How far someone has walked, and how far from the goal they are.

    If the way is too long for the shot, they start closer, so that nobody runs. Someone who pulls
    or is pulled first stands, then gathers speed.
    """
    if not seconds:
        return length, 0.0
    if action not in ("pull", "dragged_out"):
        way = min(length, FASTEST * seconds)
        done = way * min(1.0, t / seconds)
        return done, way - done
    wait = 0.32 * hurry(seconds)
    way = min(length, FASTEST * (seconds - wait))
    part, gather = min(1.0, max(0.0, (t - wait) / (seconds - wait))), 0.3
    slow = part * part / (2 * gather) if part < gather else part - gather / 2
    done = way * slow / (1 - gather / 2)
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
