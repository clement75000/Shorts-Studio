"""The people of the Roman kit, in the realistic look. Runs inside Blender.

The Roman man is built here on a free MakeHuman body (see `tools/people/make_body.py`). The
soldier is a model by Andy Woodhead, which stays outside the repository (see `assets/README.md`).
The things are the same as in the stylized look.
"""

import hashlib
import math
import random
import zipfile
from pathlib import Path

import bpy
import numpy as np
import stylized
from actors import Figure, hang_on, shade_smooth
from cloth import Toga, ridges
from mathutils import Matrix, Vector, noise
from mathutils.bvhtree import BVHTree
from shapes import Shape, put, surface

HERE = Path(__file__).parent
FINGERS = range(1, 6)


def _mesh(name: str, points, faces, material, rig, weights=None, bones=()):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(points.tolist(), [], [list(dict.fromkeys(face)) for face in faces.tolist()])
    if material:
        mesh.materials.append(material)
    thing = put(mesh)
    shade_smooth(thing)
    if weights is not None:
        for number, bone in enumerate(bones):
            used = np.nonzero(weights[:, number] > 0.001)[0]
            if len(used):
                group = thing.vertex_groups.new(name=str(bone))
                for index in used.tolist():
                    group.add([index], float(weights[index, number]), "REPLACE")
        hang_on(thing, rig)
    return thing


def _soles(points: np.ndarray, foot: str, toe: str) -> list[tuple[str, Vector]]:
    """The points under one shoe that can rest on the floor: the heel, the ball and the toes."""
    low = points[points[:, 2] < points[:, 2].min() + 0.02]
    floor, front, back = points[:, 2].min(), low[:, 1].min(), low[:, 1].max()
    middle = float(low[:, 0].mean())
    ball = front + (back - front) * 0.28
    return [
        (foot, Vector((middle, back - 0.01, floor))),
        (foot, Vector((middle, ball, floor))),
        (toe, Vector((middle, front + 0.015, floor))),
    ]


def _version() -> str:
    """Changes when this file or the body changes, so that old prepared people are not used."""
    made = hashlib.sha256()
    for path in (Path(__file__), HERE / "people" / "roman_man.npz"):
        made.update(path.read_bytes())
    return made.hexdigest()[:12]


def _keep(ready: Path, make) -> None:
    """Makes some objects, and keeps them in a Blender file for the next shots."""
    before = set(bpy.data.objects)
    make()
    made = set(bpy.data.objects) - before
    ready.parent.mkdir(parents=True, exist_ok=True)
    new = ready.with_suffix(".new.blend")
    bpy.data.libraries.write(str(new), made, fake_user=True)
    new.replace(ready)
    for thing in made:
        bpy.data.objects.remove(thing)


def _bring(ready: Path) -> list:
    with bpy.data.libraries.load(str(ready)) as (source, target):
        target.objects = list(source.objects)
    for thing in target.objects:
        bpy.context.scene.collection.objects.link(thing)
    return target.objects


def _divide(thing, levels: int) -> None:
    """Makes the surface finer, for good. The weights follow."""
    finer = thing.modifiers.new("finer", "SUBSURF")
    finer.levels = levels
    bpy.context.view_layer.objects.active = thing
    with bpy.context.temp_override(object=thing):
        bpy.ops.object.modifier_move_to_index(modifier="finer", index=0)
        bpy.ops.object.modifier_apply(modifier="finer")


def _read(mesh, what: str) -> np.ndarray:
    values = np.empty(len(mesh.vertices) * 3, np.float32)
    mesh.vertices.foreach_get(what, values)
    return values.reshape(-1, 3)


# --- The Roman man ----------------------------------------------------------------------------


def _skin() -> bpy.types.Material:
    material = bpy.data.materials.new("skin_man")
    nodes, links = material.node_tree.nodes, material.node_tree.links
    shader = nodes["Principled BSDF"]
    where = nodes.new("ShaderNodeTexCoord")
    tint = nodes.new("ShaderNodeVertexColor")
    tint.layer_name = "tint"

    def spots(scale: float, detail: float):
        node = nodes.new("ShaderNodeTexNoise")
        node.inputs["Scale"].default_value, node.inputs["Detail"].default_value = scale, detail
        links.new(where.outputs["Generated"], node.inputs["Vector"])
        return node.outputs["Fac"]

    def between(value, low: float, high: float):
        node = nodes.new("ShaderNodeMapRange")
        node.inputs["From Min"].default_value, node.inputs["From Max"].default_value = 0.3, 0.7
        node.inputs["To Min"].default_value, node.inputs["To Max"].default_value = low, high
        links.new(value, node.inputs["Value"])
        return node.outputs[0]

    shade = nodes.new("ShaderNodeVectorMath")
    shade.operation = "SCALE"
    links.new(tint.outputs["Color"], shade.inputs[0])
    links.new(between(spots(70, 7), 0.80, 1.16), shade.inputs["Scale"])
    links.new(shade.outputs[0], shader.inputs["Base Color"])
    links.new(between(spots(45, 4), 0.36, 0.56), shader.inputs["Roughness"])
    pores = nodes.new("ShaderNodeTexVoronoi")
    pores.inputs["Scale"].default_value = 900
    links.new(where.outputs["Generated"], pores.inputs["Vector"])
    normal = None
    for height, strength, distance in (
        (pores.outputs["Distance"], 0.5, 0.0006),
        (spots(320, 8), 0.55, 0.0012),
        (spots(90, 5), 0.35, 0.0022),
    ):
        bump = nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = strength
        bump.inputs["Distance"].default_value = distance
        links.new(height, bump.inputs["Height"])
        if normal:
            links.new(normal, bump.inputs["Normal"])
        normal = bump.outputs["Normal"]
    links.new(normal, shader.inputs["Normal"])
    shader.inputs["Subsurface Weight"].default_value = 0.10
    shader.inputs["Subsurface Radius"].default_value = (0.012, 0.004, 0.002)
    shader.inputs["Subsurface Scale"].default_value = 1.0
    return material


def _paint_face(skin, eyes: Vector) -> None:
    """Colors the nose, the cheeks, the lips and the beard, and cuts the wrinkles."""
    mesh = skin.data
    points, normals = _read(mesh, "co"), _read(mesh, "normal")
    x, y, z = (points - np.array(eyes)).T

    def spot(center, size):
        parts = zip((x, y, z), center, size, strict=True)
        return np.exp(-sum(((value - c) / s) ** 2 for value, c, s in parts))

    def both(center, size):
        return spot(center, size) + spot((-center[0], *center[1:]), size)

    red = 0.75 * spot((0, -0.045, -0.042), (0.018, 0.03, 0.014))
    red += 0.5 * both((0.042, -0.02, -0.035), (0.022, 0.04, 0.022))
    red += 0.6 * both((0.078, 0.07, -0.02), (0.02, 0.03, 0.04))
    dark = 0.6 * both((0.03, -0.02, -0.015), (0.018, 0.03, 0.009))
    beard = spot((0, 0, -0.098), (0.06, 0.07, 0.034))
    beard = 0.7 * np.clip(beard + both((0.05, 0.03, -0.085), (0.03, 0.05, 0.03)), 0, 1)
    lips = spot((0, -0.03, -0.0765), (0.022, 0.03, 0.0072))
    tint = np.tile((0.46, 0.245, 0.155), (len(points), 1))
    for amount, color in (
        (red, (0.50, 0.145, 0.095)),
        (dark, (0.27, 0.12, 0.09)),
        (beard, (0.31, 0.19, 0.14)),
        (lips, (0.38, 0.125, 0.10)),
    ):
        tint += np.clip(amount, 0, 1)[:, None] * (np.array(color) - tint)
    layer = mesh.color_attributes.new("tint", "FLOAT_COLOR", "POINT")
    layer.data.foreach_set("color", np.c_[tint, np.ones(len(points))].astype(np.float32).ravel())

    deep = np.zeros(len(points))
    front = y < 0.035
    rows = (
        (0.040, 0.0011, 0.030),
        (0.049, 0.0014, 0.036),
        (0.058, 0.0011, 0.034),
        (0.0665, 0.0007, 0.028),
    )
    for high, depth, wide in rows:
        line = high + 0.0045 * np.cos(x / 0.020) - 0.9 * x**2
        line += 0.0012 * np.sin(x * 260 + high * 900)
        near = np.exp(-((x / wide) ** 4)) * front
        deep += depth * np.exp(-(((z - line) / 0.0017) ** 2)) * near
        deep -= 0.35 * depth * np.exp(-(((z - line - 0.0042) / 0.0022) ** 2)) * near
    for side in (1, -1):
        out = x * side
        for number, (slope, depth) in enumerate(
            ((0.42, 0.0009), (0.10, 0.0011), (-0.22, 0.0010), (-0.55, 0.0007))
        ):
            line = -0.001 + slope * (out - 0.049) - 0.003 * number
            near = np.exp(-(((out - 0.057) / 0.009) ** 2)) * (y < 0.05)
            deep += depth * np.exp(-(((z - line) / 0.0013) ** 2)) * near
        for high, depth in ((-0.0165, 0.0011), (-0.0215, 0.0008)):
            line = high + 7 * (out - 0.028) ** 2
            near = np.exp(-(((out - 0.029) / 0.015) ** 4)) * front
            deep += depth * np.exp(-(((z - line) / 0.0014) ** 2)) * near
        frown = np.exp(-(((out - 0.0065) / 0.0014) ** 2)) * np.exp(-(((z - 0.021) / 0.009) ** 2))
        deep += 0.0010 * frown * front
    mesh.vertices.foreach_set("co", (points - normals * deep[:, None]).astype(np.float32).ravel())
    mesh.update()


def _hairline(y: float) -> float:
    """The height of the hairline above the eyes, from the forehead (y < 0) to the neck."""
    t = max(0.0, min(1.0, (y + 0.02) / 0.16))
    line = (
        (0, 0.071),
        (0.18, 0.066),
        (0.33, 0.03),
        (0.42, -0.012),
        (0.55, 0.0),
        (0.72, -0.05),
        (1, -0.09),
    )
    for (start, low), (end, high) in zip(line, line[1:], strict=False):
        if t <= end:
            return low + (high - low) * (t - start) / (end - start)
    return line[-1][1]


def _hair(tree: BVHTree, eyes: Vector, brows, rng: random.Random):
    dark, gray = (
        surface("hair_dark", (0.055, 0.042, 0.033), 0.42),
        surface("hair_gray", (0.27, 0.25, 0.225), 0.42),
    )
    hair = Shape("hair")
    crown, middle, made = Vector((0, 0.105, 0.105)), Vector((0, 0.075, 0.03)), 0
    for _ in range(160000):
        if made == 11000:
            break
        way = Vector([rng.gauss(0, 1) for _ in range(3)]).normalized()
        spot, normal, _, _ = tree.ray_cast(eyes + middle + way * 0.3, -way, 0.4)
        if spot is None:
            continue
        q = spot - eyes
        ear = abs(q.x) > 0.071 and 0.045 < q.y < 0.115 and q.z < 0.028
        if ear or q.z < _hairline(q.y) + rng.uniform(-0.004, 0.004):
            continue
        forward = (
            Vector((0, -1, -0.25)) if q.z > 0.045 else Vector((0, -0.55 if q.y < 0.10 else 0.1, -1))
        )
        comb = (q - crown).normalized() * 0.5 + forward.normalized() * 0.9
        comb += Vector([rng.gauss(0, 0.28) for _ in range(3)])
        comb = (comb - normal * comb.dot(normal)).normalized()
        aside, curl = normal.cross(comb), rng.choice((-1, 1)) * rng.uniform(0.1, 0.7)
        length = rng.uniform(0.020, 0.034) * (1 if q.z > 0.03 else 0.72)
        points, at = [], spot - normal * 0.001
        for i in range(6):
            lift = 0.0075 * math.sin(math.pi * min(1, i / 5 * 0.8 + 0.08)) + 0.001
            points.append(at + normal * lift)
            comb = (comb + aside * curl * 0.16).normalized()
            at = at + comb * length / 5
        r = rng.uniform(0.00045, 0.00095)
        sizes = [r * 0.8, r, r, r * 0.85, r * 0.6, r * 0.12]
        hair.cord(points, sizes, gray if rng.random() < 0.6 else dark, flat=1.6, sides=4)
        made += 1
    for side, brow in brows:
        x, high, size = brow[:, 0] - eyes.x, brow[:, 2] - eyes.z, brow[:, 3]
        for _ in range(230):
            out = 0.010 + 0.042 * rng.random() ** 0.9
            near = size**3 * np.exp(-(((x - side * out) / 0.006) ** 2))
            z = (high * near).sum() / near.sum() + rng.gauss(0, 0.0016) - 0.001
            spot, normal, _, _ = tree.ray_cast(
                eyes + Vector((side * out, -0.12, z)), Vector((0, 1, 0)), 0.3
            )
            if spot is None:
                continue
            t = (out - 0.01) / 0.042
            way = Vector((side * (0.35 + 0.8 * t), 0.05, (1 - 1.5 * t) * 0.7 + rng.gauss(0, 0.15)))
            way = (
                (way - normal * way.dot(normal) * 0.9).normalized() * 0.0085 * rng.uniform(0.6, 1.2)
            )
            points = [spot, spot + way * 0.5 + normal * 0.0014, spot + way + normal * 0.0006]
            hair.cord(
                points, [0.00019, 0.00017, 0.00004], gray if rng.random() < 0.3 else dark, sides=5
            )
    return hair.item()


def _eye() -> bpy.types.Material:
    material = bpy.data.materials.new("eye_man")
    nodes, links = material.node_tree.nodes, material.node_tree.links
    shader = nodes["Principled BSDF"]
    where, split, ramp = (
        nodes.new(f"ShaderNode{kind}") for kind in ("TexCoord", "SeparateXYZ", "ValToRGB")
    )
    links.new(where.outputs["Object"], split.inputs[0])
    links.new(split.outputs["Z"], ramp.inputs[0])
    links.new(ramp.outputs[0], shader.inputs["Base Color"])
    rings = ramp.color_ramp.elements
    rings[0].color, rings[1].color = (0.60, 0.47, 0.40, 1), (0.004, 0.003, 0.003, 1)
    for spot, color in (
        (0.80, (0.66, 0.60, 0.54)),
        (0.893, (0.60, 0.54, 0.49)),
        (0.905, (0.05, 0.028, 0.015)),
        (0.94, (0.17, 0.085, 0.03)),
        (0.975, (0.10, 0.045, 0.016)),
        (0.982, (0.004, 0.003, 0.003)),
    ):
        rings.new(spot).color = (*color, 1)
    shader.inputs["Roughness"].default_value = 0.08
    shader.inputs["Coat Weight"].default_value = 1
    return material


class RomanMan(Figure):
    """Claudius and other older Romans, in a toga."""

    def __init__(self, name: str):
        data = np.load(HERE / "people" / "roman_man.npz")
        points, weights = data["points"], data["weights"]
        names = [str(bone) for bone in data["bones"]]
        self.eyes = {side: data[f"eye_{side}"] for side in "lr"}
        middle = Vector((self.eyes["l"][:3] + self.eyes["r"][:3]) / 2)
        # Making his skin and hair takes a while, so it is done once for each version of this file.
        ready = READY / f"roman_man_{_version()}.blend"
        if not ready.is_file():
            _keep(ready, lambda: self._make(data, points, weights, names, middle))
        root = put(None, name=name)
        parts = _bring(ready)
        rig = next(thing for thing in parts if thing.type == "ARMATURE")
        rig.parent = root
        self.balls = {side: next(t for t in parts if t.get("eye") == side) for side in "lr"}

        limbs = {
            "hips": ["root"],
            "spine": ["spine05", "spine04", "spine03", "spine02", "spine01"],
            "head": ["neck01", "neck02", "neck03", "head"],
        }
        fingers = {}
        for s, side in (("l", "L"), ("r", "R")):
            limbs[f"upper_{s}"] = [f"upperarm01.{side}"]
            limbs[f"fore_{s}"] = [f"lowerarm01.{side}"]
            limbs[f"hand_{s}"] = [f"wrist.{side}"]
            limbs[f"thigh_{s}"] = [f"upperleg01.{side}"]
            limbs[f"shin_{s}"] = [f"lowerleg01.{side}"]
            limbs[f"foot_{s}"] = [f"foot.{side}"]
            limbs[f"toe_{s}"] = [f"toe{number}-1.{side}" for number in range(1, 6)]
            fingers[s] = [[f"finger{f}-{part}.{side}" for part in (1, 2, 3)] for f in FINGERS]
        focus = {
            "face": ("head", tuple(middle + Vector((0, 0.03, -0.03)))),
            "body": ("spine03", tuple(rig.data.bones["spine02"].head_local)),
            "hand": ("wrist.R", tuple(rig.data.bones["finger3-1.R"].head_local)),
            "feet": ("", (0, -0.06, 0.15)),
        }
        floor = []
        for shoe in (thing for thing in parts if thing.name.startswith("sandal")):
            foot = shoe.vertex_groups[0].name
            floor += _soles(_read(shoe.data, "co"), foot, foot)  # a sandal does not bend
        for side in "LR":
            knee = rig.data.bones[f"lowerleg01.{side}"].head_local
            floor.append((f"lowerleg01.{side}", knee + Vector((0, -0.055, 0))))
        touches = {
            "chest": ("spine01", *map(Vector, ((-0.02, -0.195, 1.27), (0, 1, 0), (0.7, 0, 0.7))))
        }
        twists = {s: f"lowerarm02.{s.upper()}" for s in "lr"}
        super().__init__(root, rig, limbs, fingers, focus, floor, touches, twists)

        # What the toga goes around: the trunk, the legs and the left upper arm.
        arms = [
            i
            for i, b in enumerate(names)
            if b.startswith(("lowerarm", "wrist", "finger", "metacarpal"))
        ]
        right = [i for i, b in enumerate(names) if b.startswith("upperarm") and b.endswith(".R")]
        head = [i for i, b in enumerate(names) if b not in _trunk_and_legs(names)]
        free = weights[:, arms].sum(1) + weights[:, right].sum(1) + weights[:, head].sum(1)
        used = np.unique(data["faces_body"])
        used = used[free[used] < 0.3]
        self.under, self.under_weights = np.c_[points[used], np.ones(len(used))], weights[used]
        self.names = names
        wool = surface("wool", (0.60, 0.53, 0.43), 0.95, relief=0.35, grain=420, variation=0.10)
        border = surface("purple_border", (0.15, 0.022, 0.05), 0.9, relief=0.3, grain=420)
        self.toga = Toga(root, self._body_now, wool, border)

    def _make(self, data, points, weights, names, middle: Vector) -> None:
        rig = self._skeleton(data, names)
        skin = _mesh("skin", points, data["faces_body"], _skin(), rig, weights, names)
        _divide(skin, 2)
        _paint_face(skin, middle)
        for part, color in (("teeth", (0.80, 0.72, 0.58)), ("tongue", (0.33, 0.10, 0.08))):
            _mesh(
                part, points, data[f"faces_{part}"], surface(part, color, 0.35), rig, weights, names
            )
        tree = BVHTree.FromPolygons(
            [v.co.copy() for v in skin.data.vertices],
            [list(f.vertices) for f in skin.data.polygons],
        )
        brows = ((1, data["brow_l"]), (-1, data["brow_r"]))
        hang_on(_hair(tree, middle, brows, random.Random(4)), rig, "head")  # noqa: S311
        ball, eye = {}, _eye()
        for side, (*center, size) in self.eyes.items():
            shape = Shape("eyeball")
            shape.ball((0, 0, 0), 1, eye, detail=48)
            ball[side] = shape.item(rig, center)
            ball[side].scale = (size * 0.985,) * 3
            ball[side]["eye"] = side
        self._tunic(points, weights, names, data["faces_body"], rig)
        self._sandals(points, weights, names, rig)

    @staticmethod
    def _skeleton(data, names):
        rig = bpy.data.objects.new("skeleton", bpy.data.armatures.new("skeleton"))
        bpy.context.scene.collection.objects.link(rig)
        bpy.context.view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode="EDIT")
        for number, name in enumerate(names):
            bone = rig.data.edit_bones.new(name)
            bone.head, bone.tail = data["heads"][number].tolist(), data["tails"][number].tolist()
            if bone.length < 0.001:
                bone.tail = bone.head + Vector((0, 0, 0.01))
        for number, name in enumerate(names):
            above = int(data["parents"][number])
            if above != number:
                rig.data.edit_bones[name].parent = rig.data.edit_bones[names[above]]
        bpy.ops.object.mode_set(mode="OBJECT")
        return rig

    def _tunic(self, points, weights, names, faces, rig) -> None:
        """A tunic cut from the shape of the body, with sleeves to the elbow."""

        def of(*starts):
            return weights[:, [i for i, b in enumerate(names) if b.startswith(starts)]].sum(1)

        trunk = of(
            "spine",
            "clavicle",
            "shoulder",
            "upperarm",
            "breast",
            "pelvis",
            "root",
            "upperleg",
            "neck01",
        )
        lower, neck = (
            of("lowerarm", "wrist", "finger", "metacarpal", "upperarm02"),
            of("neck", "head"),
        )
        collar = np.array(rig.data.bones["neck01"].head_local) + (0, -0.045, 0.0)
        open_neck = np.linalg.norm((points - collar) * (1, 0.9, 1), axis=1) < 0.062
        good = (trunk > 0.8) & (lower < 0.72) & (neck < 0.30) & (points[:, 2] > 0.55) & ~open_neck
        faces = faces[good[faces].all(1)]
        used = np.unique(faces)
        number = np.zeros(len(points), int)
        number[used] = np.arange(len(used))
        faces = number[faces]
        linen = surface("linen", (0.45, 0.375, 0.28), 0.95, relief=0.35, grain=480, variation=0.10)
        tunic = _mesh("tunic", points[used], faces, linen, rig, weights[used], names)
        mesh = tunic.data
        places, normals = _read(mesh, "co"), _read(mesh, "normal")
        loose = of("upperarm")[used]
        places = places + normals * (0.011 + 0.020 * np.clip(loose, 0, 1))[:, None]
        ends = np.array([edge.vertices[:] for edge in mesh.edges])
        for _ in range(8):
            total, count = np.zeros_like(places), np.zeros(len(places))
            for a, b in (ends.T, ends[:, ::-1].T):
                np.add.at(total, a, places[b])
                np.add.at(count, a, 1)
            places = 0.4 * places + 0.6 * total / np.maximum(count, 1)[:, None]
        mesh.vertices.foreach_set("co", (places + normals * 0.004).astype(np.float32).ravel())
        _divide(tunic, 3)
        places, normals = _read(mesh, "co"), _read(mesh, "normal")
        x, y, z = places.T
        down = np.maximum(0, places[:, 2].max() - z)
        soft = np.array([noise.noise(Vector((a * 6, c * 4, b * 5))) for a, b, c in places])
        fine = np.array([noise.noise(Vector((a * 22, c * 12, b * 16))) for a, b, c in places])
        fold = (
            0.0075
            * (1 - ridges(x * 50 + 2.6 * soft + 22 * down * x))
            * np.minimum(1, down / 0.1 + 0.15)
        )
        fold += 0.006 * soft + 0.0025 * fine
        mesh.vertices.foreach_set(
            "co", (places + normals * fold[:, None]).astype(np.float32).ravel()
        )
        thick = tunic.modifiers.new("thickness", "SOLIDIFY")
        thick.thickness, thick.offset = 0.0035, 1

    def _sandals(self, points, weights, names, rig) -> None:
        leather = surface(
            "sandal", (0.085, 0.036, 0.016), 0.55, relief=0.35, grain=150, variation=0.35
        )
        turn = np.linspace(0, 2 * np.pi, 48, endpoint=False)
        ring = np.stack([np.cos(turn), np.sin(turn)], 1)
        cosines = np.cos(turn[:, None] - turn[None])

        def outline(flat, extra):
            """The outline around some points, as a distance for each angle."""
            middle = flat.mean(0)
            far = ((flat - middle) @ ring.T).max(0)
            return middle, np.where(cosines > 0.05, far / np.maximum(cosines, 0.05), 9).min(
                1
            ) + extra

        for side in "LR":
            mine = [
                i
                for i, b in enumerate(names)
                if b in (f"foot.{side}", f"lowerleg02.{side}")
                or b.startswith("toe")
                and b.endswith(side)
            ]
            foot = points[weights[:, mine].sum(1) > 0.5]
            shape = Shape("sandal")
            sole = foot[foot[:, 2] < 0.035][:, :2]
            middle, size = outline(sole, 0.007)
            rings = []
            for part, high in ((0.98, -0.014), (1, -0.011), (1, -0.001), (0.985, 0.002)):
                edge = middle + ring * (size * part)[:, None]
                rings.append([shape.bm.verts.new((*spot, high)) for spot in edge.tolist()])
            for low, high in zip(rings, rings[1:], strict=False):
                for k in range(48):
                    shape.bm.faces.new((low[k], low[(k + 1) % 48], high[(k + 1) % 48], high[k]))
            shape.bm.faces.new(rings[0][::-1])
            shape.bm.faces.new(rings[-1])
            shape._finish([v for r in rings for v in r], leather)
            front, length = sole[:, 1].min(), np.ptp(sole[:, 1])
            ankle = foot[(foot[:, 2] > 0.07) & (foot[:, 2] < 0.11)].mean(0)
            straps = [
                ((middle[0], front + length * f, 0.03), (0, 1, -0.25)) for f in (0.30, 0.40, 0.50)
            ]
            straps += [
                ((ankle[0], ankle[1], 0.088), (0, 0.15, 1)),
                ((ankle[0], ankle[1], 0.115), (0, 0.05, 1)),
                ((ankle[0], ankle[1] - 0.01, 0.068), (0, 0.75, 1)),
            ]
            for center, normal in straps:
                normal = Vector(normal).normalized()
                one = (Vector((1, 0, 0)) - normal * normal.x).normalized()
                two = normal.cross(one)
                away = foot - np.array(center)
                away = away[
                    (np.abs(away @ np.array(normal)) < 0.008)
                    & (np.linalg.norm(away, axis=1) < 0.09)
                ]
                if len(away) < 5:
                    continue
                flat = np.stack([away @ np.array(one), away @ np.array(two)], 1)
                off, size = outline(flat, 0.0028)
                spots = off + ring * size[:, None]
                shape.cord(
                    [Vector(center) + one * a + two * b for a, b in spots.tolist()],
                    0.0032,
                    leather,
                    closed=True,
                    flat=2.1,
                    sides=8,
                )
            hang_on(shape.item(), rig, f"foot.{side}")

    def _body_now(self):
        moved = np.array([self.bone_matrix(name) for name in self.names])
        points = np.einsum("nb,bij,nj->ni", self.under_weights, moved, self.under)
        points /= np.maximum(self.under_weights.sum(1), 1e-6)[:, None]
        waist = self.rig.pose.bones["root"].head
        return points[:, :3], waist, self.rig.pose.bones["upperarm01.L"].head

    def apply(self, pose, frame) -> None:
        pose = dict(pose)
        for side in "lr":  # his toes can move, but the sandal does not bend with them
            pose[f"toe_{side}.rx"] = max(-11.0, pose.get(f"toe_{side}.rx", 0.0))
        super().apply(pose, frame)

    def look(self, face, frame) -> None:
        turn = Matrix.Rotation(math.radians(20 * face.get("look", 0.0)), 3, "Z")
        # The head has just been turned, so its matrix must be up to date.
        bpy.context.view_layer.update()
        moved = self.bone_matrix("head")
        head = moved.to_3x3()
        way = head @ turn @ Vector((0, -1, 0.04))
        for side, ball in self.balls.items():
            ball.location = moved @ Vector(self.eyes[side][:3])
            ball.rotation_euler = way.to_track_quat("Z", "Y").to_euler()
            if frame is not None:
                ball.keyframe_insert("location", frame=frame)
                ball.keyframe_insert("rotation_euler", frame=frame)

    def before_render(self) -> None:
        self.toga.update()


def _trunk_and_legs(names) -> set[str]:
    starts = (
        "spine",
        "clavicle",
        "shoulder",
        "breast",
        "pelvis",
        "root",
        "upperleg",
        "lowerleg",
        "foot",
        "toe",
        "upperarm",
    )
    return {name for name in names if name.startswith(starts)}


# --- The soldier ------------------------------------------------------------------------------

SOLDIER = "rigged-for-ue4-roman-free.zip"
ASSETS = Path()  # set by the stage, with the folder where prepared models are kept
READY = Path()


class MissingModel(Exception):
    """A downloaded model is not on this computer. The message says how to get it."""


def _prepare_soldier(ready: Path) -> None:
    """Unpacks and cleans the downloaded model once, then keeps it as a Blender file."""
    archive = ASSETS / SOLDIER
    if not archive.is_file():
        raise MissingModel(f"{SOLDIER} is not in the assets folder. See assets/README.md")
    ready.parent.mkdir(parents=True, exist_ok=True)
    model = ready.with_suffix(".fbx")
    with zipfile.ZipFile(archive) as outer:
        inner = next(name for name in outer.namelist() if name.lower().endswith(".zip"))
        with outer.open(inner) as file, zipfile.ZipFile(file) as source:
            name = next(name for name in source.namelist() if name.lower().endswith(".fbx"))
            model.write_bytes(source.read(name))  # one file, under a name of our own
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=str(model))
    made = {thing.name.split(".")[0]: thing for thing in set(bpy.data.objects) - before}
    bpy.data.objects.remove(made.pop("Scutum_04_01"))
    rig = made["root"]
    bpy.context.view_layer.update()
    for thing in made.values():
        if thing is not rig:
            place = thing.matrix_world.copy()
            thing.parent = None
            thing.data.transform(place)
            thing.matrix_world = Matrix.Identity(4)
            shade_smooth(thing)
            for modifier in list(thing.modifiers):
                thing.modifiers.remove(modifier)
    rig.data.transform(rig.matrix_world)
    rig.matrix_world = Matrix.Identity(4)
    _sheathe(made["Sword2_1"], made["Scabbard"], rig)
    for name, thing in made.items():
        if name == "root":
            continue
        # The boots go 4 cm below the floor in the original.
        thing.data.transform(Matrix.Translation((0, 0, 0.041)))
        hang_on(thing, rig, "pelvis" if name == "Sword2_1" else None)
        _finish_material(name, thing.data.materials[0])
    rig.data.transform(Matrix.Translation((0, 0, 0.041)))
    bpy.data.libraries.write(str(ready), set(made.values()), fake_user=True)
    for thing in made.values():
        bpy.data.objects.remove(thing)
    model.unlink()


def _finish_material(name: str, material) -> None:
    metal, rough, skin, coat = {
        "Helmet3": (0.9, 0.34, 0, 0),
        "Armour_top": (0.9, 0.36, 0, 0),
        "Full_figure_42_T_pose 02": (0.9, 0.36, 0, 0),
        "Sword2_1": (0.8, 0.3, 0, 0),
        "Scabbard": (0.35, 0.45, 0, 0),
        "Dangles": (0.15, 0.65, 0, 0),
        "Tunic_1": (0, 0.92, 0, 0),
        "New_eye": (0, 0.08, 0, 1),
        "New_eye_2": (0, 0.08, 0, 1),
        "New_head": (0, 0.48, 0.08, 0),
        "New_arms": (0, 0.55, 0.05, 0),
        "New_legs": (0, 0.55, 0.05, 0),
        "Boots": (0, 0.82, 0, 0),
    }.get(name, (0, 0.7, 0, 0))
    nodes, links = material.node_tree.nodes, material.node_tree.links
    shader = next(node for node in nodes if node.type == "BSDF_PRINCIPLED")
    for what, value in (
        ("Metallic", metal),
        ("Roughness", rough),
        ("Subsurface Weight", skin),
        ("Coat Weight", coat),
        ("Alpha", 1),
        ("Emission Strength", 0),
    ):
        for link in list(shader.inputs[what].links):
            links.remove(link)
        shader.inputs[what].default_value = value
    shader.inputs["Subsurface Radius"].default_value = (0.012, 0.004, 0.002)
    if name == "Boots":  # darker leather
        color = shader.inputs["Base Color"].links[0].from_socket
        shade = nodes.new("ShaderNodeVectorMath")
        shade.operation = "MULTIPLY"
        shade.inputs[1].default_value = (0.42, 0.32, 0.26)
        links.new(color, shade.inputs[0])
        links.new(shade.outputs[0], shader.inputs["Base Color"])


def _sheathe(sword, scabbard, rig) -> None:
    """Moves the sword from the hand into the scabbard."""

    def axes(thing):
        points = _read(thing.data, "co").astype(float)
        middle = points.mean(0)
        _, _, ways = np.linalg.svd(points - middle, full_matrices=False)
        return points, Vector(middle), Vector(ways[0]), Vector(ways[1])

    points, middle, blade, wide = axes(sword)
    case, case_middle, down, case_wide = axes(scabbard)
    if (rig.data.bones["hand_r"].head_local - middle).dot(blade) > 0:
        blade = -blade
    if down.z > 0:
        down = -down
    tip = max((Vector(p) - middle).dot(blade) for p in points)
    end = max((Vector(p) - case_middle).dot(down) for p in case)
    wide = (wide - blade * wide.dot(blade)).normalized()
    case_wide = (case_wide - down * case_wide.dot(down)).normalized()
    held = Matrix((blade, wide, blade.cross(wide))).transposed()
    worn = Matrix((down, case_wide, down.cross(case_wide))).transposed()
    turn = (worn @ held.transposed()).to_4x4()
    to = Matrix.Translation(case_middle + down * (end - 0.02))
    sword.data.transform(to @ turn @ Matrix.Translation(-(middle + blade * tip)))


class RomanSoldier(Figure):
    def __init__(self, name: str):
        ready = READY / "roman_soldier.blend"
        if not ready.is_file():
            _prepare_soldier(ready)
        root = put(None, name=name)
        parts = {thing.name.split(".")[0]: thing for thing in _bring(ready)}
        rig = next(thing for thing in parts.values() if thing.type == "ARMATURE")
        rig.parent = root
        limbs = {
            "hips": ["pelvis"],
            "spine": ["spine_01", "spine_02", "spine_03"],
            "head": ["neck_01", "head"],
        }
        fingers = {}
        for s in "lr":
            limbs[f"upper_{s}"], limbs[f"fore_{s}"] = [f"upperarm_{s}"], [f"lowerarm_{s}"]
            limbs[f"hand_{s}"] = [f"hand_{s}"]
            limbs[f"thigh_{s}"], limbs[f"shin_{s}"] = [f"thigh_{s}"], [f"calf_{s}"]
            limbs[f"foot_{s}"], limbs[f"toe_{s}"] = [f"foot_{s}"], [f"ball_{s}"]
            kinds = ("thumb", "index", "middle", "ring", "pinky")
            fingers[s] = [[f"{kind}_0{part}_{s}" for part in (1, 2, 3)] for kind in kinds]
        head = rig.data.bones["head"].head_local
        focus = {
            "face": ("head", tuple(head + Vector((0, -0.05, 0.05)))),
            "body": (
                "spine_02",
                tuple(rig.data.bones["spine_02"].head_local + Vector((0, 0, 0.08))),
            ),
            "hand": ("hand_r", tuple(rig.data.bones["middle_01_r"].head_local)),
            "feet": ("", (0, -0.06, 0.15)),
        }
        boots, floor = _read(parts["Boots"].data, "co"), []
        for s, mine in (("l", boots[:, 0] > 0), ("r", boots[:, 0] < 0)):
            floor += _soles(boots[mine], f"foot_{s}", f"ball_{s}")
            knee = rig.data.bones[f"calf_{s}"].head_local
            floor.append((f"calf_{s}", knee + Vector((0, -0.06, 0))))
        sword = _read(parts["Sword2_1"].data, "co")
        # What is always under the tunic is left out, or a thigh would come through the cloth.
        legs, hem = parts["New_legs"], _read(parts["Tunic_1"].data, "co")[:, 2].min()
        shown = np.nonzero(_read(legs.data, "co")[:, 2] < hem + 0.09)[0].tolist()
        legs.vertex_groups.new(name="below the tunic").add(shown, 1.0, "REPLACE")
        cut = legs.modifiers.new("under the tunic", "MASK")
        cut.vertex_group = "below the tunic"
        # The same for the arms under the sleeves.
        arms, sleeve = parts["New_arms"], _read(parts["Tunic_1"].data, "co")[:, 0].max()
        bare = np.nonzero(np.abs(_read(arms.data, "co")[:, 0]) > sleeve - 0.055)[0].tolist()
        arms.vertex_groups.new(name="below the sleeves").add(bare, 1.0, "REPLACE")
        cut = arms.modifiers.new("under the sleeves", "MASK")
        cut.vertex_group = "below the sleeves"
        # Under the leather guards the arm is a little thinner, or it comes through at the elbow.
        guard = np.abs(_read(parts["Wrist_guard1"].data, "co")[:, 0])
        side = np.abs(_read(arms.data, "co")[:, 0])
        covered = np.nonzero((side > guard.min() + 0.006) & (side < guard.max() - 0.01))[0]
        arms.vertex_groups.new(name="below the guards").add(covered.tolist(), 1.0, "REPLACE")
        thin = arms.modifiers.new("under the guards", "DISPLACE")
        thin.vertex_group, thin.mid_level, thin.strength = "below the guards", 0.0, -0.011
        high = sword[:, 2].max() - sword[:, 2]
        hilt = sword[(high > 0.05) & (high < 0.11)].mean(0)  # where a hand holds it
        knee = rig.data.bones["calf_l"].head_local
        top = _read(parts["Armour_top"].data, "co")
        heart = np.abs(top - (0.04, 0, 1.34)) < (0.03, 1, 0.03)
        chest = (0.04, top[heart.all(1), 1].min() - 0.004, 1.34)
        touches = {
            "hilt": ("pelvis", hilt + (0.02, 0.012, 0.012), (-1, -0.5, -0.4), (-0.35, -1, -0.15)),
            "chest": ("spine_03", chest, (0, 1, 0), (0.9, 0, 0.45)),
            "knee_l": ("thigh_l", knee + Vector((0, -0.058, 0.030)), (0, 1, 0.3), (0, 0.4, -1)),
        }
        touches = {name: (bone, *map(Vector, where)) for name, (bone, *where) in touches.items()}
        twists = {s: f"lowerarm_twist_01_{s}" for s in "lr"}
        super().__init__(root, rig, limbs, fingers, focus, floor, touches, twists)


MODELS = stylized.MODELS | {"roman_man": RomanMan, "roman_soldier": RomanSoldier}
