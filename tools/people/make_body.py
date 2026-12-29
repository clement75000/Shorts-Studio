"""Makes the body of a person of the realistic kit from MakeHuman's free data.

The result is a small file in the kit's `people` folder, so nobody needs MakeHuman to use the app.
MakeHuman's bodies, shapes and skeletons are free of rights (CC0 1.0). To run this again:

    git clone --depth 1 https://github.com/makehumancommunity/makehuman.git
    python tools/people/make_body.py makehuman/makehuman/data roman_man
"""

import json
import sys
from pathlib import Path

import numpy as np

KIT = Path(__file__).parents[2] / "concepts" / "last_60_seconds" / "kit" / "people"
OLD = 0.92
# How much of each MakeHuman shape makes the person.
PEOPLE = {
    "roman_man": {
        "macrodetails/caucasian-male-old": OLD,
        "macrodetails/caucasian-male-young": 1 - OLD,
        "macrodetails/universal-male-old-averagemuscle-averageweight": OLD,
        "macrodetails/universal-male-young-averagemuscle-averageweight": 1 - OLD,
        "head/head-age-incr": 0.8,
        "head/head-scale-vert-incr": 0.15,
        "head/head-scale-horiz-incr": 0.25,
        "head/head-scale-depth-incr": 0.2,
        "nose/nose-hump-incr": 0.45,
        "nose/nose-volume-incr": 0.2,
        "eyes/l-eye-scale-incr": 0.45,
        "eyes/r-eye-scale-incr": 0.45,
        "eyes/l-eye-bag-incr": 0.5,
        "eyes/r-eye-bag-incr": 0.5,
    }
}
UNITS = "expression/units/caucasian/"
AFRAID = {
    "eyebrows-left-inner-up": 1,
    "eyebrows-right-inner-up": 1,
    "eyebrows-left-up": 0.55,
    "eyebrows-right-up": 0.55,
    "eye-left-opened-up": 1,
    "eye-right-opened-up": 1,
    "mouth-open": 0.33,
    "mouth-retraction": 0.15,
    "neck-platysma": 0.25,
}
PARTS = {
    "body": ["body"],
    "teeth": ["helper-upper-teeth", "helper-lower-teeth"],
    "tongue": ["helper-tongue"],
}


def read_base(data: Path):
    points, faces, group = [], {}, ""
    for line in (data / "3dobjs" / "base.obj").open(encoding="utf-8"):
        words = line.split()
        if not words:
            continue
        if words[0] == "v":
            points.append([float(x) for x in words[1:4]])
        elif words[0] == "g":
            group = words[1]
        elif words[0] == "f":
            faces.setdefault(group, []).append([int(x.split("/")[0]) - 1 for x in words[1:]])
    return np.array(points), faces


def read_shape(data: Path, name: str):
    index, moves = [], []
    for line in (data / "targets" / f"{name}.target").open(encoding="utf-8"):
        if line.strip() and not line.startswith("#"):
            words = line.split()
            index.append(int(words[0]))
            moves.append([float(x) for x in words[1:4]])
    return np.array(index, int), np.array(moves).reshape(-1, 3)


def change(data: Path, points, shapes):
    points = points.copy()
    for name, amount in shapes.items():
        index, moves = read_shape(data, name)
        points[index] += moves * amount
    return points


def to_blender(points):
    """MakeHuman: y up, decimeters, facing +z. Blender: z up, meters, facing -y."""
    return np.stack([points[:, 0], -points[:, 2], points[:, 1]], 1) * 0.1


def main(data: Path, name: str) -> None:
    base, faces = read_base(data)
    calm = to_blender(change(data, base, PEOPLE[name]))
    units = {UNITS + unit: amount for unit, amount in AFRAID.items()}
    afraid = to_blender(change(data, base, PEOPLE[name] | units))
    floor = calm[sorted({i for face in faces["body"] for i in face})][:, 2].min()
    calm[:, 2] -= floor
    afraid[:, 2] -= floor

    skeleton = json.loads((data / "rigs" / "default.mhskel").read_text(encoding="utf-8"))
    weights = json.loads((data / "rigs" / "default_weights.mhw").read_text(encoding="utf-8"))
    joints = {joint: calm[index].mean(0) for joint, index in skeleton["joints"].items()}
    bones = list(skeleton["bones"])
    table = np.zeros((len(calm), len(bones)), np.float32)
    for bone, pairs in weights["weights"].items():
        for index, weight in pairs:
            table[int(index), bones.index(bone)] = weight

    kept = sorted({i for groups in PARTS.values() for g in groups for f in faces[g] for i in f})
    number = {old: new for new, old in enumerate(kept)}
    saved = {
        "points": afraid[kept].astype(np.float32),
        "weights": table[kept],
        "bones": np.array(bones),
        "parents": np.array([bones.index(skeleton["bones"][b]["parent"] or b) for b in bones]),
        "heads": np.array([joints[skeleton["bones"][b]["head"]] for b in bones], np.float32),
        "tails": np.array([joints[skeleton["bones"][b]["tail"]] for b in bones], np.float32),
    }
    for part, groups in PARTS.items():
        quads = [[number[i] for i in face] for g in groups for face in faces[g]]
        saved[f"faces_{part}"] = np.array([(q + q[-1:])[:4] for q in quads], np.int32)
    for side, group in (("l", "helper-l-eye"), ("r", "helper-r-eye")):
        eye = afraid[sorted({i for face in faces[group] for i in face})]
        low, high = eye.min(0), eye.max(0)
        saved[f"eye_{side}"] = np.array([*((low + high) / 2), (high - low).max() / 2], np.float32)
        side_name = "left" if side == "l" else "right"
        index, moves = read_shape(data, f"{UNITS}eyebrows-{side_name}-up")
        size = np.linalg.norm(moves, axis=1)[:, None]
        saved[f"brow_{side}"] = np.hstack([afraid[index], size]).astype(np.float32)
    KIT.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(KIT / f"{name}.npz", **saved)
    print(KIT / f"{name}.npz", (KIT / f"{name}.npz").stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
