"""Builds one kept 3D part alone, and makes a picture of it. Runs inside Blender.

    blender --background --python part.py -- --kit KIT --ready DIR --part FILE --kind thing \\
        --picture FILE
"""

import argparse
import importlib
import math
import sys
import traceback
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).parent))

from stage import LENS, PORTRAIT, SENSOR, STYLES, call, load_code, set_render  # noqa: E402

PEOPLE = ("man", "woman")
SEEN = {"MESH", "CURVE", "SURFACE", "META", "FONT", "CURVES", "POINTCLOUD"}
SMALLEST, LARGEST = 0.01, 400.0  # meters
EYES = 1.65


def dress(code, kind: str, kit: Path, style: str, ready: Path) -> tuple[Vector, Vector]:
    """Puts the clothes on the plain person of the kit, then moves them, as in a shot."""
    sys.path.insert(0, str(kit))
    import moves

    look = importlib.import_module(style)
    look.READY = ready
    person = look.MODELS[kind](kind)
    before = moves.last_state([])
    person.apply(moves.pose(kind, "stand", 0.0, 3.0, before, 0.0), None)
    bpy.context.view_layer.update()
    call(code.build, person)
    person.apply(moves.pose(kind, "look_around", 1.0, 3.0, before, 0.0), None)
    person.before_render()
    return Vector((-0.45, -0.3, 0)), Vector((0.45, 0.3, 1.85))


def build(code, kind: str) -> tuple[Vector, Vector]:
    """Builds a place or a thing. Returns the two corners of its box."""
    before = set(bpy.context.scene.objects)
    call(code.build)
    bpy.context.view_layer.update()
    graph = bpy.context.evaluated_depsgraph_get()
    corners = [
        thing.matrix_world @ Vector(corner)
        for thing in bpy.context.scene.objects
        if thing not in before and thing.type in SEEN and not thing.hide_render
        for corner in thing.evaluated_get(graph).bound_box
    ]
    if not corners:
        raise RuntimeError("build() makes nothing that can be seen")
    low = Vector(min(corner[axis] for corner in corners) for axis in range(3))
    high = Vector(max(corner[axis] for corner in corners) for axis in range(3))
    size = (high - low).length
    if not SMALLEST < size < LARGEST:
        raise RuntimeError(f"it is {size:.3f} meters large. Use real sizes")
    middle = (low + high) / 2
    if kind == "thing" and max(abs(middle.x), abs(middle.y)) > size:
        raise RuntimeError("it stands far from 0, 0, 0")
    return low, high


def film(kind: str, low: Vector, high: Vector) -> None:
    data = bpy.data.cameras.new("camera")
    data.sensor_fit, data.sensor_height, data.lens = "VERTICAL", SENSOR, LENS
    if kind == "place":  # from its front, at the height of the eyes
        data.lens = 24
        deep = min(high.y - low.y, 24.0)
        focus = Vector(((low.x + high.x) / 2, (low.y + high.y) / 2, EYES))
        eye = focus - Vector((0, deep * 0.45, 0))
    else:
        focus, box = (low + high) / 2, (high - low) / 2
        view = SENSOR / 2 / LENS  # half the height that is seen at one meter
        wide = box.xy.length
        tall = box.z + wide * 0.3  # it is seen a little from above
        away = wide + 1.12 * max(wide / PORTRAIT, tall) / view
        eye = focus + Vector((0.42, -0.86, 0.3)).normalized() * away
    data.clip_start, data.clip_end = 0.01, 2000
    camera = bpy.data.objects.new("camera", data)
    camera.location = eye
    camera.rotation_euler = (focus - eye).to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.collection.objects.link(camera)
    bpy.context.scene.camera = camera
    if kind == "place":  # a closed room has no daylight
        glow = bpy.data.lights.new("lamp", "POINT")
        glow.energy, glow.shadow_soft_size = 12 * max(1.0, deep), 0.4
        lamp = bpy.data.objects.new("lamp", glow)
        lamp.location = eye + Vector((0, 0, 0.4))
        bpy.context.scene.collection.objects.link(lamp)


def set_light() -> None:
    """Plain daylight and a gray floor, as in a museum."""
    scene = bpy.context.scene
    scene.world = bpy.data.worlds.new("daylight")
    scene.world.use_nodes = True
    sky = next(n for n in scene.world.node_tree.nodes if n.type == "BACKGROUND")
    sky.inputs["Color"].default_value = (0.55, 0.6, 0.68, 1)
    sky.inputs["Strength"].default_value = 0.6
    light = bpy.data.lights.new("sun", "SUN")
    light.energy, light.angle = 2.6, 0.1
    sun = bpy.data.objects.new("sun", light)
    sun.rotation_euler = (math.radians(48), 0, math.radians(-35))
    scene.collection.objects.link(sun)
    mesh = bpy.data.meshes.new("floor")
    far = 500
    corners = [(-far, -far, -0.01), (far, -far, -0.01), (far, far, -0.01), (-far, far, -0.01)]
    mesh.from_pydata(corners, [], [(0, 1, 2, 3)])
    gray = bpy.data.materials.new("floor")
    gray.use_nodes = True
    skin = next(n for n in gray.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    skin.inputs["Base Color"].default_value = (0.35, 0.35, 0.35, 1)
    mesh.materials.append(gray)
    scene.collection.objects.link(bpy.data.objects.new("floor", mesh))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--part", type=Path, required=True)
    parser.add_argument("--kind", choices=("place", "thing", *PEOPLE), required=True)
    parser.add_argument("--kit", type=Path, required=True)
    parser.add_argument("--style", choices=STYLES, default="realistic")
    parser.add_argument("--ready", type=Path, required=True)
    parser.add_argument("--picture", type=Path, required=True)
    options = parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    set_light()
    code = load_code(options.part)
    if not hasattr(code, "build"):
        raise RuntimeError("the file has no function named build")
    if options.kind in PEOPLE:
        corners = dress(code, options.kind, options.kit, options.style, options.ready)
    else:
        corners = build(code, options.kind)
    film(options.kind, *corners)
    set_render("eevee", 540, 960, 100, 24)
    bpy.context.scene.render.filepath = str(options.picture)
    bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        traceback.print_exc()
        print(f"SHOT STOPPED: {error or type(error).__name__}", flush=True)
        sys.exit(1)
