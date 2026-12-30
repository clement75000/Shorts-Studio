"""The people of the neutral kit, in the realistic look. Runs inside Blender.

They are plain adults in simple gray clothes, on free MakeHuman bodies (see
`tools/people/make_body.py`). Claude gives each person of a story their own face, hair and clothes.
The things are the same as in the stylized look.
"""

import hashlib
import math
import random
from pathlib import Path

import bmesh
import bpy
import numpy as np
import stylized
from actors import Figure, hang_on, shade_smooth
from mathutils import Matrix, Vector, noise
from mathutils.bvhtree import BVHTree
from shapes import Shape, put, surface

HERE = Path(__file__).parent
FINGERS = range(1, 6)
ASSETS = Path()  # set by the stage, with the folder where prepared models are kept
READY = Path()


def ridges(phase: np.ndarray) -> np.ndarray:
    """Round folds with sharp valleys, from 0 to 1."""
    return np.abs(np.sin(phase)) ** 0.6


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


def _version(person: str) -> str:
    """Changes when this file or the body changes, so that old prepared people are not used."""
    made = hashlib.sha256()
    for path in (Path(__file__), HERE / "people" / f"{person}.npz"):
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


TRUNK = ("spine", "clavicle", "shoulder", "breast", "pelvis", "root")
LEGS = ("upperleg", "lowerleg")


def _of(weights: np.ndarray, names: list[str], *starts: str) -> np.ndarray:
    """How much each point of the body follows the bones whose names start like this."""
    return weights[:, [i for i, name in enumerate(names) if name.startswith(starts)]].sum(1)


# --- A person ---------------------------------------------------------------------------------


def _skin() -> bpy.types.Material:
    material = bpy.data.materials.new("skin")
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
    """Colors the nose, the cheeks and the lips."""
    mesh = skin.data
    points = _read(mesh, "co")
    x, y, z = (points - np.array(eyes)).T

    def spot(center, size):
        parts = zip((x, y, z), center, size, strict=True)
        return np.exp(-sum(((value - c) / s) ** 2 for value, c, s in parts))

    def both(center, size):
        return spot(center, size) + spot((-center[0], *center[1:]), size)

    red = 0.35 * spot((0, -0.045, -0.042), (0.018, 0.03, 0.014))
    red += 0.35 * both((0.042, -0.02, -0.035), (0.022, 0.04, 0.022))
    red += 0.4 * both((0.078, 0.07, -0.02), (0.02, 0.03, 0.04))
    dark = 0.25 * both((0.03, -0.02, -0.015), (0.018, 0.03, 0.009))
    lips = spot((0, -0.03, -0.0765), (0.022, 0.03, 0.0072))
    tint = np.tile((0.46, 0.245, 0.155), (len(points), 1))
    for amount, color in (
        (red, (0.50, 0.145, 0.095)),
        (dark, (0.27, 0.12, 0.09)),
        (lips, (0.38, 0.125, 0.10)),
    ):
        tint += np.clip(amount, 0, 1)[:, None] * (np.array(color) - tint)
    layer = mesh.color_attributes.new("tint", "FLOAT_COLOR", "POINT")
    layer.data.foreach_set("color", np.c_[tint, np.ones(len(points))].astype(np.float32).ravel())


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
    dark = surface("hair_dark", (0.055, 0.042, 0.033), 0.42)
    lighter = surface("hair_lighter", (0.085, 0.064, 0.048), 0.42)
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
        hair.cord(points, sizes, lighter if rng.random() < 0.4 else dark, flat=1.6, sides=4)
        made += 1
    for side, brow in brows:
        x, high, size = brow[:, 0] - eyes.x, brow[:, 2] - eyes.z, brow[:, 3]
        for _ in range(230):
            out = 0.010 + 0.042 * rng.random() ** 0.9
            near = size**3 * np.exp(-(((x - side * out) / 0.006) ** 2))
            z = (high * near).sum() / near.sum() + rng.gauss(0, 0.0016)
            z -= 0.001 + 0.007 * (1 - (out - 0.01) / 0.042) ** 2  # the inner end is not raised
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
                points,
                [0.00019, 0.00017, 0.00004],
                lighter if rng.random() < 0.3 else dark,
                sides=5,
            )
    return hair.item()


def _eye() -> bpy.types.Material:
    material = bpy.data.materials.new("eye")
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


class Person(Figure):
    """A plain adult in a sweater, trousers and closed shoes."""

    def __init__(self, person: str, name: str):
        data = np.load(HERE / "people" / f"{person}.npz")
        points, weights = data["points"], data["weights"]
        names = [str(bone) for bone in data["bones"]]
        self.eyes = {side: data[f"eye_{side}"] for side in "lr"}
        middle = Vector((self.eyes["l"][:3] + self.eyes["r"][:3]) / 2)
        # The skin and the hair take a while, so they are made once for each version of this file.
        ready = READY / f"{person}_{_version(person)}.blend"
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
        for shoe in (thing for thing in parts if thing.name.startswith("shoe")):
            foot = shoe.vertex_groups[0].name
            floor += _soles(_read(shoe.data, "co"), foot, foot)  # a shoe does not bend
        for side in "LR":
            knee = rig.data.bones[f"lowerleg01.{side}"].head_local
            floor.append((f"lowerleg01.{side}", knee + Vector((0, -0.055, 0))))
        trunk = points[np.unique(data["faces_body"])]
        high = rig.data.bones["spine01"].head_local.z
        near = trunk[(np.abs(trunk[:, 2] - high) < 0.03) & (np.abs(trunk[:, 0]) < 0.05)]
        heart = (-0.02, float(near[:, 1].min()) - 0.045, high)
        knee = rig.data.bones["lowerleg01.L"].head_local + Vector((0, -0.075, 0.03))
        touches = {
            "chest": ("spine01", *map(Vector, (heart, (0, 1, 0), (0.7, 0, 0.7)))),
            "knee_l": ("upperleg02.L", *map(Vector, (knee, (0, 1, 0.3), (0, 0.4, -1)))),
        }
        twists = {s: f"lowerarm02.{s.upper()}" for s in "lr"}
        super().__init__(root, rig, limbs, fingers, focus, floor, touches, twists)

    def _make(self, data, points, weights, names, middle: Vector) -> None:
        rig = self._skeleton(data, names)
        # What is always under the clothes is left out, or it would come through them.
        dressed = _of(weights, names, *TRUNK, *LEGS, "upperarm", "lowerarm01", "foot", "toe")
        neck = rig.data.bones["neck01"].head_local.z - 0.04
        ankles = (points[:, 2] > 0.05) & (points[:, 2] < 0.22)  # seen when a foot rolls
        hidden = (dressed > 0.95) & (points[:, 2] < neck) & ~ankles
        faces = data["faces_body"]
        shown = faces[~hidden[faces].all(1)]
        skin = _mesh("skin", points, shown, _skin(), rig, weights, names)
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
        self._clothes(points, weights, names, data["faces_body"], rig)
        self._shoes(points, weights, names, rig)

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

    def _clothes(self, points, weights, names, faces, rig) -> None:
        """A sweater and trousers, cut from the shape of the body."""
        bones = rig.data.bones
        hips, neck = bones["root"].head_local.z, np.array(bones["neck01"].head_local)
        hand = _of(weights, names, "wrist", "finger", "metacarpal")
        above = _of(weights, names, "neck", "head")
        collar = np.linalg.norm((points - neck - (0, -0.03, 0.01)) * (1, 0.9, 1), axis=1) < 0.066
        arms = _of(weights, names, "upperarm", "lowerarm")
        top = _of(weights, names, *TRUNK, "upperleg", "upperarm", "lowerarm", "neck01") > 0.8
        top &= (hand < 0.35) & (above < 0.30) & (points[:, 2] > hips - 0.16) & ~collar
        # Close to the body under the sweater, wider below.
        legs = np.clip((hips - 0.18 - points[:, 2]) / 0.2, 0, 1)
        bottom = _of(weights, names, *TRUNK, *LEGS, "foot") > 0.8
        bottom &= (points[:, 2] > 0.085) & (points[:, 2] < hips + 0.09)
        sweater = surface("plain_sweater", (0.36, 0.36, 0.36), 0.95, relief=0.3, grain=420)
        cloth = surface("plain_trousers", (0.13, 0.13, 0.135), 0.95, relief=0.3, grain=480)
        cut = (points, weights, names, faces, rig)
        hem = np.where(arms < 0.4, hips - 0.09, 0)  # the sleeves have their own end
        self._garment("sweater", *cut, top, 0.024 + 0.004 * np.clip(arms, 0, 1), hem, sweater)
        self._garment("trousers", *cut, bottom, 0.006 + 0.014 * legs, 0.0, cloth)

    @staticmethod
    def _garment(name, points, weights, names, faces, rig, good, loose, hem, material) -> None:
        """Cloth over the good points of the body, `loose` meters away from it, down to `hem`."""
        faces = faces[good[faces].all(1)]
        used = np.unique(faces)
        number = np.zeros(len(points), int)
        number[used] = np.arange(len(used))
        garment = _mesh(name, points[used], number[faces], material, rig, weights[used], names)
        mesh = garment.data
        places, normals = _read(mesh, "co"), _read(mesh, "normal")
        places = places + normals * loose[used][:, None]
        ends = np.array([edge.vertices[:] for edge in mesh.edges])
        sides = np.zeros(len(mesh.edges), int)
        np.add.at(sides, [loop.edge_index for loop in mesh.loops], 1)
        edge = np.unique(ends[sides == 1])  # smoothing would pull the ends inside the body
        fixed = places[edge]
        for _ in range(8):
            total, count = np.zeros_like(places), np.zeros(len(places))
            for a, b in (ends.T, ends[:, ::-1].T):
                np.add.at(total, a, places[b])
                np.add.at(count, a, 1)
            places = 0.4 * places + 0.6 * total / np.maximum(count, 1)[:, None]
            places[edge] = fixed
        places = places + normals * 0.004
        places[:, 2] = np.maximum(places[:, 2], np.broadcast_to(hem, len(points))[used])
        mesh.vertices.foreach_set("co", places.astype(np.float32).ravel())
        _divide(garment, 2)
        places, normals = _read(mesh, "co"), _read(mesh, "normal")
        x, _, z = places.T
        down = np.maximum(0, z.max() - z)
        soft = np.array([noise.noise(Vector((a * 6, c * 4, b * 5))) for a, b, c in places])
        fine = np.array([noise.noise(Vector((a * 22, c * 12, b * 16))) for a, b, c in places])
        fold = 0.004 * (1 - ridges(x * 50 + 2.6 * soft + 22 * down * x))
        fold = fold * np.minimum(1, down / 0.1 + 0.15) + 0.005 * soft + 0.002 * fine
        moved = places + normals * fold[:, None]
        mesh.vertices.foreach_set("co", moved.astype(np.float32).ravel())
        thick = garment.modifiers.new("thickness", "SOLIDIFY")
        thick.thickness, thick.offset = 0.0035, 1

    @staticmethod
    def _shoes(points, weights, names, rig) -> None:
        """Closed shoes: a smooth shape around each foot."""
        leather = surface("plain_shoe", (0.05, 0.05, 0.05), 0.5, relief=0.15, grain=150)
        for side in "LR":
            mine = [i for i, b in enumerate(names) if b.startswith(("foot", "toe", "lowerleg02"))]
            mine = [i for i in mine if names[i].endswith(side)]
            foot = points[(weights[:, mine].sum(1) > 0.5) & (points[:, 2] < 0.135)]
            middle = foot.mean(0)
            away = foot - middle
            shape = Shape("shoe")
            for spot in middle + away * (1 + 0.009 / np.linalg.norm(away, axis=1))[:, None]:
                shape.bm.verts.new(spot.tolist())
            made = bmesh.ops.convex_hull(shape.bm, input=shape.bm.verts[:])
            inside = {v for v in made["geom_interior"] + made["geom_unused"]}
            bmesh.ops.delete(shape.bm, geom=list(inside), context="VERTS")
            shape._finish(shape.bm.verts[:], leather)
            shoe = shape.item()
            smooth = shoe.modifiers.new("smooth", "REMESH")
            smooth.mode, smooth.voxel_size, smooth.use_smooth_shade = "VOXEL", 0.006, True
            soft = shoe.modifiers.new("soft", "SMOOTH")
            soft.factor, soft.iterations = 0.5, 6
            # The new shape must be final before it follows a bone: a remesh forgets the bones.
            bpy.context.view_layer.update()
            seen = shoe.evaluated_get(bpy.context.evaluated_depsgraph_get())
            made = bpy.data.meshes.new_from_object(seen)
            shoe.modifiers.clear()
            shoe.data = made
            hang_on(shoe, rig, f"foot.{side}")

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


def man(name: str) -> Person:
    return Person("man", name)


def woman(name: str) -> Person:
    return Person("woman", name)


MODELS = stylized.MODELS | {"man": man, "woman": woman}
