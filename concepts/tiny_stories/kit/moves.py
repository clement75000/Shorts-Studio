"""How the models of `kit.toml` move, as plain numbers. This file does not need Blender.

A pose is a dictionary such as {"leg_l.rx": -30}: a joint, then what changes. `rx`, `ry` and `rz`
turn it in degrees, `dx`, `dy` and `dz` move it in meters, `sx`, `sy` and `sz` are its size, and
`small` shrinks it, from 0 to 1. Models look toward -Y. A positive `rx` leans forward; a negative
one lifts an arm or a leg forward.
"""

import math

Pose = dict[str, float]
FASTEST = 0.58  # meters per second, on very short legs: two or three steps a second
LEG = 0.24  # meters, from the hip to the ankle
STEP = 0.24
AWAY = 0.98  # a part that is not shown; exactly 1 would break its shadows

ONCE = {"bloom", "fly_up"}  # if the next shot asks for the same action, it shows the end of it
KEEPS: dict[str, str] = {}  # nobody stays down in this kit
TRAVELS = {"walk", "drift"}


def ease(value: float) -> float:
    value = min(1.0, max(0.0, value))
    return value * value * (3 - 2 * value)


def between(one: Pose, two: Pose, part: float) -> Pose:
    """Both must have the same sizes (`sx`, `sy`, `sz`), because a missing one counts as 0."""
    names = one.keys() | two.keys()
    return {n: one.get(n, 0.0) * (1 - part) + two.get(n, 0.0) * part for n in names}


def drift(t: float, seed: float = 0.0) -> float:
    """A slow, uneven movement between -1 and 1, the same every time. Nobody stands still."""
    slow = math.sin(1.7 * t + seed) + math.sin(2.9 * t + 2.1 * seed)
    return 0.35 * slow + 0.3 * math.sin(4.3 * t + 3.7 * seed)


# --- The creature -----------------------------------------------------------------------------


def face(eyes=1.0, joy=0.0, smile=0.0, frown=0.0, gape=0.0, brows=0.0, worry=0.0) -> Pose:
    """`eyes` is how open they are, and `joy` replaces them by two happy curves."""
    made = {
        "smile.small": AWAY * (1 - smile),
        "frown.small": AWAY * (1 - frown),
        "gape.small": AWAY * (1 - gape),
        "brow_l.dz": 0.035 * brows,
        "brow_r.dz": 0.035 * brows,
        "brow_l.ry": 20 * worry,
        "brow_r.ry": -20 * worry,
    }
    for side in "lr":
        made |= {
            f"eye_{side}.small": AWAY * joy,
            f"joy_{side}.small": AWAY * (1 - joy),
            f"eye_{side}.sx": 1.0,
            f"eye_{side}.sy": 1.0,
            f"eye_{side}.sz": eyes,
        }
    return made


def body(size: float = 1.0) -> Pose:
    """Taller or flatter, with the same volume."""
    wide = 1 / math.sqrt(size)
    return {"spine.sx": wide, "spine.sy": wide, "spine.sz": size}


CALM = face(smile=1)
HAPPY = face(joy=1, gape=1, brows=0.5)
SAD = face(eyes=0.62, frown=1, worry=1)
AMAZED = face(eyes=1.14, gape=0.75, brows=1)
ASLEEP = face(eyes=0.08, smile=0.7)
RELAXED: Pose = {"arm_l.ry": -24, "arm_r.ry": 24, "fore_l.rx": -16, "fore_r.rx": -16}


def blink(t: float, pose: Pose) -> Pose:
    """Closes the eyes for a moment, every three seconds."""
    moment = (t + 2.1) % 3.1
    shut = math.sin(math.pi * moment / 0.42) ** 2 if moment < 0.42 else 0.0
    return pose | {f"eye_{s}.sz": pose[f"eye_{s}.sz"] * (1 - 0.88 * shut) for s in "lr"}


def stand(t: float, _seconds: float) -> Pose:
    breath = math.sin(2.4 * t)
    made = CALM | RELAXED | body(1 + 0.014 * breath)
    return blink(t, made) | {
        "spine.ry": 1.8 * drift(t * 0.6, 1),
        "head.rz": 9 * drift(t * 0.6, 2),
        "head.ry": 5 * drift(t * 0.5, 3),
        "leaf.rx": 7 * drift(t, 4),
        "arm_l.rx": 4 * drift(t * 0.8, 5),
        "arm_r.rx": 4 * drift(t * 0.8, 6),
    }


def leg(side: str, phase: float) -> tuple[Pose, float]:
    """One leg of a walk, and how much lower the hips must be for its foot to touch the floor.

    The foot on the floor moves back exactly as fast as the body moves forward.
    """
    phase %= 1.0
    lift = 0.0
    if phase < 0.5:
        ahead = STEP * (0.5 - 2 * phase)
    else:
        part = 2 * phase - 1
        ahead = STEP * (ease(part) - 0.5)
        lift = 0.055 * math.sin(math.pi * part) ** 2
    angle = math.asin(ahead / LEG)
    turn = math.degrees(angle)
    made = {f"leg_{side}.rx": -turn, f"foot_{side}.rx": turn, f"leg_{side}.dz": lift}
    return made, LEG * (1 - math.cos(angle))


def walk(distance: float, t: float, _seconds: float) -> Pose:
    phase = distance / (2 * STEP)
    left, left_low = leg("l", phase)
    right, right_low = leg("r", phase + 0.5)
    low = left_low if phase % 1.0 < 0.5 else right_low  # the leg on the floor carries the body
    turn = 2 * math.pi * phase
    aside = math.sin(turn + 0.3)
    made = CALM | body(1 + 0.02 * math.cos(2 * turn)) | left | right
    return blink(t, made) | {
        "hips.dz": -low,
        "spine.rx": 5,
        "spine.ry": 7 * aside,
        "head.ry": -4 * aside,
        "leaf.rx": -10 + 9 * math.cos(2 * turn - 0.8),
        "arm_l.ry": -34,
        "arm_r.ry": 34,
        "arm_l.rx": 26 * math.cos(turn),
        "arm_r.rx": -26 * math.cos(turn),
        "fore_l.rx": -20,
        "fore_r.rx": -20,
    }


def look_up(t: float, seconds: float) -> Pose:
    part = ease(t / max(0.5, seconds * 0.35))
    wonder = (
        AMAZED
        | body(1.03)
        | {
            "spine.rx": -7,
            "head.rx": -24 + 1.5 * drift(t, 1),
            "head.rz": 5 * drift(t * 0.7, 2),
            "leaf.rx": 16 + 4 * drift(t, 3),
            "arm_l.ry": -34,
            "arm_r.ry": 34,
            "arm_l.rx": -12,
            "arm_r.rx": -12,
            "fore_l.rx": -30,
            "fore_r.rx": -30,
        }
    )
    return between(stand(t, seconds), blink(t, wonder), part)


HOP = 0.72  # seconds from one jump to the next
IN_AIR = (0.30, 0.86)  # the part of a jump during which it is in the air


def jump(t: float, seconds: float) -> Pose:
    """It gathers itself, flies up, lands and gives way: weight is what makes a jump real."""
    part = (t % HOP) / HOP
    off, down = IN_AIR
    high, size = 0.0, 1.0
    if off < part < down:
        air = (part - off) / (down - off)
        high = 0.30 * 4 * air * (1 - air)
        size = 1 + 0.10 * math.sin(math.pi * air)
    else:  # from the landing to the next take-off
        ground = ((part - down) % 1.0) / (1 - down + off)
        size = 1 - 0.15 * math.sin(math.pi * ground)
    up = ease(t / 0.35)
    wave = 9 * math.sin(2 * math.pi * t / HOP)
    joy = (
        HAPPY
        | body(size)
        | {
            "hips.dz": high,
            "leaf.rx": -60 * high,
            "head.rx": -8,
            "arm_l.ry": -138 + wave,
            "arm_r.ry": 138 - wave,
            "fore_l.rx": -12,
            "fore_r.rx": -12,
            "foot_l.rx": 90 * high,
            "foot_r.rx": 90 * high,
        }
    )
    # The arms and the face come in slowly, but the first jump is as high as the others.
    return between(stand(t, seconds), joy, up) | {"hips.dz": high} | body(size)


def surprised(t: float, seconds: float) -> Pose:
    part = ease(t / 0.26)
    after = max(0.0, t - 0.2)
    shake = math.exp(-5 * after) * math.sin(13 * after)
    hop = 0.09 * math.sin(math.pi * min(1.0, t / 0.36)) ** 2
    shock = AMAZED | {
        "spine.rx": -9 + 5 * shake,
        "head.rx": -4 + 1.5 * drift(t, 1),
        "head.rz": 3 * drift(t, 2),
        "leaf.rx": 22 + 16 * shake,
        "arm_l.ry": -72 + 3 * drift(t, 3),
        "arm_r.ry": 72 + 3 * drift(t, 4),
        "fore_l.rx": -55,
        "fore_r.rx": -55,
    }
    made = between(stand(t, seconds), shock | body(1.0), part)
    return made | body(1 + 0.07 * part + 0.05 * shake) | {"hips.dz": hop}


def sad(t: float, seconds: float) -> Pose:
    sigh = math.sin(1.7 * t)
    down = (
        SAD
        | body(0.95 + 0.02 * sigh)
        | {
            "spine.rx": 9 - 1.5 * sigh,
            "head.rx": 15 + 1.5 * drift(t * 0.6, 1),
            "head.rz": 7 * drift(t * 0.4, 2),
            "leaf.rx": 62 + 3 * drift(t * 0.7, 3),
            "arm_l.ry": -9,
            "arm_r.ry": 9,
            "arm_l.rx": -8 + 2 * sigh,
            "arm_r.rx": -8 + 2 * sigh,
        }
    )
    return between(stand(t, seconds), blink(t, down), 0.6 + 0.4 * ease(t / 0.7))


def laugh(t: float, seconds: float) -> Pose:
    beat = math.sin(2 * math.pi * 2.3 * t)
    joy = (
        HAPPY
        | body(1 + 0.028 * beat)
        | {
            "spine.rx": -6 + 2 * beat,
            "head.rx": -9 + 2.5 * beat,
            "head.ry": 6 * drift(t * 0.8, 1),
            "leaf.rx": 10 * beat,
            "arm_l.rx": -34,
            "arm_r.rx": -34,
            "arm_l.ry": 4,
            "arm_r.ry": -4,
            "fore_l.rx": -58 + 4 * beat,
            "fore_r.rx": -58 + 4 * beat,
        }
    )
    return between(stand(t, seconds), joy, ease(t / 0.4))


def wave(t: float, seconds: float) -> Pose:
    up = ease(t / 0.45)
    made = stand(t, seconds)
    hello = made | {
        "arm_r.ry": 142 + 17 * math.sin(2 * math.pi * 1.7 * t),
        "fore_r.rx": -6,
        "spine.ry": -4,
        "head.ry": 7,
    }
    return between(made, hello, up)


def reach(t: float, seconds: float) -> Pose:
    part = ease(t / max(0.4, seconds * 0.35))
    strain = drift(t * 1.4, 1)
    stretch = (
        face(eyes=1.08, gape=0.45, brows=0.8)
        | body(1.09 + 0.012 * strain)
        | {
            "spine.rx": 6,
            "head.rx": -17,
            "leaf.rx": 10 + 5 * strain,
            "arm_l.rx": -118 + 5 * strain,
            "arm_r.rx": -118 - 5 * strain,
            "arm_l.ry": -10,
            "arm_r.ry": 10,
            "fore_l.rx": -8,
            "fore_r.rx": -8,
        }
    )
    return between(stand(t, seconds), blink(t, stretch), part)


def sleep(t: float, _seconds: float) -> Pose:
    breath = math.sin(1.5 * t)
    return (
        ASLEEP
        | RELAXED
        | body(0.97 + 0.025 * breath)
        | {
            "spine.rx": 4,
            "head.rx": 13 - 4 * breath,
            "head.ry": 7,
            "leaf.rx": 38 - 5 * breath,
        }
    )


# --- Things -----------------------------------------------------------------------------------

PETALS = 7


def petals(opened: float) -> Pose:
    """0 is a closed bud and 1 is a wide flower."""
    return {f"petal_{i}.rx": 8 + 72 * opened for i in range(PETALS)}


def sway(t: float) -> Pose:
    return {
        "stem.rx": 2.2 * drift(t * 0.7, 1),
        "stem.ry": 2.6 * drift(t * 0.6, 2),
        "neck.rx": 12 + 3 * drift(t * 0.7, 3),
        "neck.ry": 3 * drift(t * 0.6, 4),
    }


def closed(t: float, _seconds: float) -> Pose:
    return sway(t) | petals(0)


def opened(t: float, _seconds: float) -> Pose:
    return sway(t) | petals(1) | {"neck.rx": 34 + 3 * drift(t * 0.7, 3)}


def bloom(t: float, seconds: float) -> Pose:
    """It opens a little too far, then settles."""
    time = max(0.5, min(1.4, seconds * 0.6))
    part = min(1.0, t / time)
    much = ease(part) + 0.13 * math.sin(math.pi * part) * part
    return between(closed(t, seconds), opened(t, seconds), much)


def droop(t: float, _seconds: float) -> Pose:
    return petals(0.18) | {
        "stem.rx": 13 + 1.2 * drift(t * 0.5, 1),
        "stem.ry": 2 * drift(t * 0.5, 2),
        "neck.rx": 98 + 4 * drift(t * 0.6, 3),
        "leaf_l.ry": 34,
        "leaf_r.ry": -34,
    }


DROPS = 12
FALL = 1.25  # meters, from the cloud to the grass
FALLING = 0.62  # seconds


def drops(t: float | None) -> Pose:
    made = {}
    for i in range(DROPS):
        if t is None:
            made |= {f"drop_{i}.dz": 0.0, f"drop_{i}.small": AWAY}
            continue
        part = (t / FALLING + i * 0.618) % 1.0
        size = min(1.0, part / 0.15, (1 - part) / 0.08)
        made |= {f"drop_{i}.dz": -FALL * part**1.5, f"drop_{i}.small": AWAY * (1 - size)}
    return made


def floating(t: float, _seconds: float) -> Pose:
    return drops(None) | {
        "cloud.dz": 0.045 * math.sin(1.6 * t),
        "cloud.ry": 2.5 * drift(t * 0.6, 1),
        "cloud.rz": 4 * drift(t * 0.4, 2),
    }


def drifting(_distance: float, t: float, seconds: float) -> Pose:
    return floating(t, seconds) | {"cloud.ry": 5 * math.sin(1.9 * t)}


def rain(t: float, seconds: float) -> Pose:
    return floating(t, seconds) | drops(t)


def lie(t: float, _seconds: float) -> Pose:
    return {
        "star.dz": 0.13,
        "star.rx": -52,
        "star.ry": 9,
        "light.small": 0.18 + 0.18 * math.sin(2.2 * t),
    }


def hover(t: float, _seconds: float) -> Pose:
    return {
        "star.dz": 0.86 + 0.05 * math.sin(1.9 * t),
        "star.rz": 26 * math.sin(1.1 * t),
        "star.ry": 6 * drift(t * 0.7, 1),
        "light.small": 0.1 + 0.1 * math.sin(2.2 * t),
    }


def fly_up(t: float, seconds: float) -> Pose:
    """It sinks a little first, then leaves faster and faster."""
    part = min(1.0, t / max(1.0, seconds)) if seconds else 1.0
    high = 0.86 - 0.09 * math.sin(math.pi * min(1.0, part / 0.35)) ** 2
    high += min(3.4, 1.35 * max(1.0, seconds)) * max(0.0, (part - 0.2) / 0.8) ** 2
    return {"star.dz": high, "star.rz": 200 * part**2, "star.ry": 0.0, "light.small": 0.0}


POSES = {
    "sprout": {
        "stand": stand,
        "walk": walk,
        "look_up": look_up,
        "jump": jump,
        "surprised": surprised,
        "sad": sad,
        "laugh": laugh,
        "wave": wave,
        "reach": reach,
        "sleep": sleep,
    },
    "flower": {"closed": closed, "bloom": bloom, "open": opened, "droop": droop},
    "little_cloud": {"float": floating, "drift": drifting, "rain": rain},
    "star": {"lie": lie, "hover": hover, "fly_up": fly_up},
}


def travel(length: float, t: float, seconds: float, _action: str = "") -> tuple[float, float]:
    """How far someone has moved, and how far from the goal they are.

    If the way is too long for the shot, they start closer, so that nobody runs.
    """
    if not seconds:
        return length, 0.0
    way = min(length, FASTEST * seconds)
    done = way * min(1.0, t / seconds)
    return done, way - done


def pose(model: str, action: str, t: float, seconds: float, before: str = "", far: float = 0.0):
    """The pose at one moment. `before` is the action of the shot before, `far` the way moved."""
    if action in TRAVELS:
        return POSES[model][action](far, t, seconds)
    if action in ONCE and before == action:
        return POSES[model][action](99.0, seconds)
    return POSES[model][action](t, seconds)


def last_state(earlier: list[str]) -> str:
    """The action that still shapes someone, from the actions of the earlier shots."""
    return earlier[-1] if earlier else ""
