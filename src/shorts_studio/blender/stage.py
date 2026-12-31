"""Builds one shot of a shot list, and renders it. Runs inside Blender.

It knows cameras and time, but nothing about a concept: the places, models and movements come from
the concept's kit folder, which has `places.py`, `moves.py`, and one file per look, such as
`realistic.py`.

    blender --background --python stage.py -- --plan shots.json --shot shot-01 \\
        --kit KIT --ready DIR --out DIR
"""

import argparse
import importlib
import importlib.util
import json
import math
import shutil
import sys
import traceback
from pathlib import Path

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Matrix, Vector

FPS = 24
STYLES = ("stylized", "realistic")
SAVED = "The saved style of the series"
SENSOR = 36.0  # millimeters, along the height of the picture
LENS = 50.0
VIEW = SENSOR / LENS  # height seen at one meter
PORTRAIT = 9 / 16
# How much the picture shows from top to bottom, in meters, and how blurred the rest is.
HEIGHTS = {"detail": 0.74, "close": 0.98, "medium": 1.95, "wide": 4.4}
APERTURES = {"detail": 2.8, "close": 2.0, "medium": 1.4, "wide": 0.9}
PARTS = {"detail": "face", "close": "face", "medium": "body", "wide": "body"}
HAND_ACTIONS = {"grab", "pull"}
QUICK_STEP = 4  # pictures between two checks, when only one picture is wanted
CAMERA_MEMORY = 12  # pictures after which the camera has forgotten where someone was
ELBOW_ROOM = 0.45  # meters between two people
PITCHES = {"floor": 0.0, "eye": 4.0, "high": 42.0}
# Sides from which the camera tries to look, best first, in degrees from the front.
SIDES = (22, -22, 38, -38, 8, -8, 55, -55, 72, -72, 90, -90, 108, -108, 130, -130, 160, -160, 180)


class Stage:
    def __init__(self, plan: dict, shot: dict, kit: Path, style: str, assets: Path, ready: Path):
        sys.path[:0] = [str(kit), str(Path(__file__).parent)]
        import moves
        import places

        look = importlib.import_module(style)  # the look of the people and things
        look.ASSETS, look.READY = assets, ready
        self.moves = moves
        self.shot = shot
        self.frames = shot["frames"]
        self.seconds = self.frames / FPS
        self.wanted: int | None = None  # the only picture to make, for a storyboard
        number = plan["shots"].index(shot)
        kinds = {member["id"]: member["model"] for member in plan["cast"]}
        place = places.PLACES[shot["place"]]
        self.spots = place.spots
        place.build()
        place.light[shot["light"]]()
        self.members = {member["id"]: member for member in shot["cast"]}
        self.kinds = kinds
        self.before = {}
        self.mistakes: dict[str, list[int]] = {}  # what is wrong, and in which pictures
        self.actors = {}
        for name in self.members:
            earlier = [
                member["action"]
                for other in plan["shots"][:number]
                for member in other["cast"]
                if member["id"] == name
            ]
            self.before[name] = moves.last_state(earlier)
            self.actors[name] = look.MODELS[kinds[name]](name)
            self.actors[name].root["cast"] = name
        camera = shot["camera"]
        # Seen from above, only hair would show: the head tilts back a little.
        above = camera["height"] == "high" and camera["framing"] == "close"
        self.looks_up = {camera["target"]} if above else set()
        self.turn = dict.fromkeys(self.members, 0.0)  # extra turn toward the camera

    # --- People and things ---

    def way(self, name: str) -> tuple[Vector, Vector]:
        member = self.members[name]
        start = Vector((*self.spots[member["spot"]][0], 0))
        goal = Vector((*self.spots[member["goes_to"]][0], 0)) if member["goes_to"] else start
        return start, goal

    def where(self, name: str, t: float) -> tuple[Vector, float]:
        """The position of someone at a time, and how far they have walked."""
        start, goal = self.way(name)
        action = self.members[name]["action"]
        if action not in self.moves.TRAVELS or start == goal:
            return start, 0.0
        done, left = self.moves.travel((goal - start).length, t, self.seconds, action)
        return goal + (start - goal).normalized() * left, done

    def facing(self, name: str) -> Vector:
        """The direction in which someone looks."""
        member = self.members[name]
        start, goal = self.way(name)
        if member["action"] == "walk" and start != goal:
            return (goal - start).normalized()
        spot, natural = self.spots[member["spot"]]
        target = None
        if member["faces"] in self.members:
            target = self.way(member["faces"])[0]
        elif member["faces"] in self.spots:
            target = Vector((*self.spots[member["faces"]][0], 0))
        if target is None or (target - start).length < 0.05:
            return Vector((*natural, 0)).normalized()
        return (target - start).normalized()

    def set_poses(self, t: float, frame: int | None = None) -> None:
        """Puts everyone in place at a time. Whoever is touched comes before whoever touches."""
        poses = {name: self.pose(name, t) for name in self.members}
        for pose in list(poses.values()):
            for channel in [channel for channel in pose if channel.startswith("on_")]:
                model, what = channel.removeprefix("on_").split(".")
                value = pose.pop(channel)
                for other in self.members:
                    if self.kinds[other] == model:
                        poses[other][f"{model}.{what}"] = value

        def order(name: str) -> tuple[bool, bool]:
            touches = any(".their_" in channel for channel in poses[name])
            return self.actors[name].is_person, touches

        for name in sorted(poses, key=order):
            actor, look = self.actors[name], self.facing(name)
            spot, _ = self.where(name, t)
            yaw = math.atan2(look.x, -look.y) + math.radians(self.turn[name] * 0.52)
            actor.root.location, actor.root.rotation_euler = spot, (0, 0, yaw)
            actor.place = Matrix.Translation(spot) @ Matrix.Rotation(yaw, 4, "Z")
            actor.others = lambda what, name=name: self.touch(name, what)
            actor.apply(poses[name], frame)
            if frame is not None:
                actor.root.keyframe_insert("location", frame=frame)
                actor.root.keyframe_insert("rotation_euler", frame=frame)

    def pose(self, name: str, t: float) -> dict[str, float]:
        actor, member = self.actors[name], self.members[name]
        _, far = self.where(name, t)
        pose = dict(
            self.moves.pose(
                self.kinds[name], member["action"], t, self.seconds, self.before[name], far
            )
        )
        if self.turn[name] and actor.is_person:
            turned = pose.get("head.rz", 0) * 0.6 + self.turn[name] * 0.25
            pose["head.rz"] = max(-48.0, min(48.0, turned))
        if name in self.looks_up:
            pose["head.rx"] = pose.get("head.rx", 0) - 24
        return pose

    def touch(self, name: str, what: str):
        """Where a hand of someone goes: a place of the person they face, or another model."""
        if what.startswith("their_"):
            other = self.actors.get(self.members[name]["faces"])
            return other and other.touch(what.removeprefix("their_"))
        for other in self.members:
            if self.kinds[other] == what:
                return self.actors[other].touch(what)
        return None

    def animate(self) -> None:
        frames = range(1, self.frames + 1)
        if self.wanted:
            frames = sorted({self.wanted, *frames[::QUICK_STEP]})
        for frame in frames:
            self.set_poses((frame - 1) / FPS, frame)
            self.check(frame)

    def check(self, frame: int) -> None:
        """Looks for mistakes that can be measured, and remembers when each one was seen."""
        people = [name for name in self.members if self.actors[name].is_person]
        for name in people:
            for problem in self.actors[name].problems():
                self.mistakes.setdefault(f"{name}: {problem}", []).append(frame)
        for number, name in enumerate(people):
            for other in people[number + 1 :]:
                way = self.actors[name].place.translation - self.actors[other].place.translation
                if way.length < ELBOW_ROOM:
                    problem = f"{name} and {other} stand in the same place"
                    self.mistakes.setdefault(problem, []).append(frame)

    # --- Camera ---

    def focus(self, t: float, with_cloth: bool = False) -> Vector:
        """The point at which the camera looks."""
        camera = self.shot["camera"]
        target, framing = camera["target"], camera["framing"]
        if target in self.spots:
            low = 0.2 if framing == "detail" else 1.0
            return Vector((*self.spots[target][0], low))
        self.set_poses(t)
        bpy.context.view_layer.update()
        if with_cloth:
            for actor in self.actors.values():
                actor.before_render()
            bpy.context.view_layer.update()
        actor = self.actors[target]
        part = PARTS[framing]
        if framing == "detail":
            if camera["height"] == "floor":
                part = "feet"
            elif self.members[target]["action"] in HAND_ACTIONS:
                part = "hand"
        spot = actor.point(part)
        partner = self.partner()
        spot = spot.lerp(self.body(partner), 0.5) if partner else spot
        if camera["height"] == "floor" and framing != "detail":
            spot.z += HEIGHTS[framing] * 0.2  # less floor in the picture
        return spot

    def body(self, name: str) -> Vector:
        return self.actors[name].point("body")

    def partner(self) -> str | None:
        """Someone or something in front of the target, that belongs in a medium picture too."""
        camera = self.shot["camera"]
        target = camera["target"]
        if camera["framing"] != "medium" or target not in self.members:
            return None
        here, look = self.way(target)[1], self.facing(target)
        for name, member in self.members.items():
            way = self.way(name)[1] - here
            together = target in (member["faces"], name) or self.members[target]["faces"] == name
            if name != target and together and 0 < way.length < 1.7 and way.dot(look) > 0:
                return name
        return None

    def aim(self) -> tuple[Vector, float]:
        """Chooses the side with the best view: the target visible, and seen from the front."""
        camera = self.shot["camera"]
        target = camera["target"]
        partner = self.partner()
        height = HEIGHTS[camera["framing"]]
        if target in self.actors and camera["framing"] == "close":
            height *= getattr(self.actors[target], "close", 1.0)
        if partner and self.moves.KEEPS.keys() & self._doing(target):
            height *= 0.75  # they are down, so the camera can come closer
        middle = self.seconds * 0.5
        ends = []
        if partner or camera["move"] == "follow":  # the camera moves with them
            ends = [self.focus(0.0), self.focus(self.seconds)]
        focus = self.focus(middle, with_cloth=True)
        look = (
            self.facing(target) if target in self.members else Vector((*self.spots[target][1], 0))
        )
        pitch = math.radians(PITCHES[camera["height"]])
        best = None
        for rank, side in enumerate(SIDES):
            flat = Matrix.Rotation(math.radians(side), 3, "Z") @ look
            way = Vector((flat.x * math.cos(pitch), flat.y * math.cos(pitch), math.sin(pitch)))
            shown = height
            if partner:  # wide enough for both, however they stand
                between = self.body(partner) - self.body(target)
                across = abs(between.dot(Vector((-flat.y, flat.x, 0))))
                shown = max(height, (across + 0.74) / PORTRAIT)
            for part in (1.0, 0.8, 0.65) if not partner else (1.0,):
                eye = focus + way * shown / VIEW * part
                if camera["height"] == "floor":
                    eye.z = max(0.09, min(0.14, focus.z))
                seen = self._seen(eye, focus, shown * part)
                for end in ends:  # nothing may come before the camera on its way
                    there = end + eye - focus
                    if self._in_wall(there) or self._hit(there, there.lerp(end, 0.5), {target}):
                        seen = 0.0
                score = seen * 10 - rank * (0.03 if partner else 0.28) - (1 - part) * 7
                if best is None or score > best[0]:
                    best = (score, (eye - focus), side)
        return best[1], best[2]

    def _doing(self, name: str) -> set[str]:
        return {self.before[name], self.members[name]["action"]}

    def _seen(self, eye: Vector, focus: Vector, height: float) -> float:
        """The part of the target that is not hidden, from 0 to 1. A camera in a wall sees 0."""
        if self._in_wall(eye):
            return 0.0
        target = self.shot["camera"]["target"]
        partner = self.partner()
        own = {target, partner} - {None}
        ahead = (focus - eye).normalized()
        across = ahead.cross(Vector((0, 0, 1))).normalized()
        points = [focus, focus, focus]
        reach = height * 0.16
        points += [focus + across * reach, focus - across * reach]
        points += [focus + Vector((0, 0, reach)), focus - Vector((0, 0, reach * 0.6))]
        if self.shot["camera"]["framing"] == "detail":
            points = [focus, focus + across * 0.08, focus - across * 0.08]
        if partner:  # both must be seen, side by side rather than one behind the other
            pair = [self.body(target), self.body(partner)]
            apart = abs((pair[0] - pair[1]).dot(across)) / (pair[0] - pair[1]).length
            seen = [not self._hit(eye, point, own) for point in pair]
            return 0.5 * sum(seen) - 0.9 * abs(apart - 0.85)
        return sum(not self._hit(eye, point, own) for point in points) / len(points)

    def _in_wall(self, eye: Vector) -> bool:
        steps = (Vector((0.14, 0, 0)), Vector((0, 0.14, 0)), Vector((0, 0, 0.07)))
        return any(self._hit(eye, eye + way, set()) for step in steps for way in (step, -step))

    def _hit(self, start: Vector, end: Vector, ignored: set[str]) -> bool:
        graph = bpy.context.evaluated_depsgraph_get()
        way = end - start
        length, way = way.length - 0.05, way.normalized()  # stops just before the target
        for _ in range(60):
            hit, point, _, _, thing, _ = bpy.context.scene.ray_cast(
                graph, start, way, distance=length
            )
            if not hit:
                return False
            top = thing
            while top.parent:
                top = top.parent
            if top.get("cast") not in ignored and not thing.get("see_through"):
                return True
            gone = (point - start).length + 0.004
            start, length = start + way * gone, length - gone
            if length <= 0:
                return False
        return False

    def film(self) -> None:
        camera = self.shot["camera"]
        offset, side = self.aim()
        target = camera["target"]
        if target in self.members and abs(side) > 45 and self.actors[target].is_person:
            # An actor turns a little so that the audience sees the face.
            self.turn[target] = side
        data = bpy.data.cameras.new("camera")
        data.sensor_fit, data.sensor_height, data.lens = "VERTICAL", SENSOR, LENS
        data.clip_start, data.clip_end = 0.02, 60
        data.dof.use_dof = True
        data.dof.aperture_fstop = APERTURES[camera["framing"]]
        eye = bpy.data.objects.new("camera", data)
        bpy.context.scene.collection.objects.link(eye)
        bpy.context.scene.camera = eye
        if camera["framing"] != "wide" and camera["height"] != "floor" or self.partner():
            # A small light beside the camera, so that eyes are never lost in the shade.
            glow = bpy.data.lights.new("eye light", "AREA")
            glow.color, glow.size = (1.0, 0.9, 0.78), 0.35
            glow.energy = 3.2 * offset.length_squared
            near = bpy.data.objects.new("eye light", glow)
            near.location, near.parent = (-0.25, 0.10, 0.0), eye
            bpy.context.scene.collection.objects.link(near)
        first = self.focus(self.seconds * 0.5)
        across = offset.cross(Vector((0, 0, 1))).normalized()
        smooth = None
        frames = range(1, self.frames + 1)
        if self.wanted:
            frames = frames[max(0, self.wanted - CAMERA_MEMORY) : self.wanted]
        for frame in frames:
            t = (frame - 1) / FPS
            part = (frame - 1) / max(1, self.frames - 1) - 0.5
            focus = self.focus(t)
            smooth = focus if smooth is None else smooth.lerp(focus, 0.6 if self.partner() else 0.3)
            # Two people who move together must both stay in the picture.
            base = smooth if camera["move"] == "follow" or self.partner() else first
            spot = base + offset
            if camera["move"] == "push_in":
                spot = base + offset * (1 - 0.2 * part)
            elif camera["move"] == "pull_back":
                spot = base + offset * (1 + 0.2 * part)
            elif camera["move"] == "slide":
                spot = spot + across * offset.length * 0.22 * part
            elif camera["move"] == "rise":
                spot = spot + Vector((0, 0, offset.length * 0.25 * part))
            spot.z = max(0.07, spot.z)
            eye.location = spot
            eye.rotation_euler = (smooth - spot).to_track_quat("-Z", "Y").to_euler()
            data.dof.focus_distance = (smooth - spot).length
            eye.keyframe_insert("location", frame=frame)
            eye.keyframe_insert("rotation_euler", frame=frame)
            data.dof.keyframe_insert("focus_distance", frame=frame)


WIDTH, HEIGHT = 1080, 1920  # places are given in pixels of the full picture
FACE = 0.14  # meters from the middle of a toy's face to its edge; a real head is smaller


def on_screen(stage: Stage) -> dict[str, dict[str, list[int]]]:
    """Where faces and things are in this picture: left, top, right and bottom, in pixels.

    Claude's code can mark a face or a thing that it built, with `face_of` or `seen_as`.
    """
    faces, things = {}, {}
    for name, actor in stage.actors.items():
        if actor.is_person:
            faces[name] = _around(actor.point("face"), FACE * getattr(actor, "close", 1.0))
        else:
            things[name] = _box(_corners(actor.root))
    for thing in bpy.context.scene.objects:
        for mark, found in (("face_of", faces), ("seen_as", things)):
            if name := thing.get(mark):
                found[str(name)] = _box(_corners(thing))
    return {
        "faces": {name: box for name, box in faces.items() if box},
        "things": {name: box for name, box in things.items() if box},
    }


def _around(spot: Vector, reach: float) -> list[int] | None:
    turn = bpy.context.scene.camera.matrix_world.to_3x3()
    across, up = turn.col[0].normalized() * reach, turn.col[1].normalized() * reach
    return _box([spot + across, spot - across, spot + up, spot - up])


def _corners(thing) -> list[Vector]:
    graph = bpy.context.evaluated_depsgraph_get()
    found = []
    for one in (thing, *thing.children_recursive):
        if one.type in {"MESH", "CURVE", "FONT", "SURFACE", "META"} and not one.hide_render:
            now = one.evaluated_get(graph)
            found += [now.matrix_world @ Vector(corner) for corner in now.bound_box]
    return found


def _box(points: list[Vector]) -> list[int] | None:
    """What the camera sees of these points. Nothing if they are behind it or outside."""
    scene = bpy.context.scene
    seen = [world_to_camera_view(scene, scene.camera, point) for point in points]
    seen = [spot for spot in seen if spot.z > 0.01]
    if not seen:
        return None
    across, down = [spot.x * WIDTH for spot in seen], [(1 - spot.y) * HEIGHT for spot in seen]
    left, right = max(0, min(across)), min(WIDTH, max(across))
    top, bottom = max(0, min(down)), min(HEIGHT, max(down))
    if right - left < 1 or bottom - top < 1:
        return None
    return [round(value) for value in (left, top, right, bottom)]


def note_places(stage: Stage, frame: int, out: Path) -> None:
    """Adds a line for this picture. The app can work without it, so it never stops a render."""
    try:
        line = json.dumps({"frame": frame, **on_screen(stage)})
    except Exception as error:
        print(f"The places of picture {frame} are not known: {error}", flush=True)
        return
    with (out / "places.jsonl").open("a", encoding="utf-8") as file:
        file.write(f"{line}\n")


def load_code(path: Path | None, whose: str = "Claude's 3D code"):
    """Claude's own work on the scenes of this video, if there is any, or that of a style."""
    if path is None:
        return None
    found = importlib.util.spec_from_file_location("scene_code", path)
    module = importlib.util.module_from_spec(found)
    call(found.loader.exec_module, module, whose=whose)
    return module


def call(work, *values, whose: str = "Claude's 3D code") -> None:
    try:
        work(*values)
    except Exception as error:
        where = traceback.extract_tb(error.__traceback__)[-1]
        name = type(error).__name__
        raise RuntimeError(f"{whose}, line {where.lineno}: {name}: {error}") from error


class SavedStyle:
    """A saved style of the series: settings of the picture, and code that finishes the scenes."""

    def __init__(self, folder: Path):
        given = json.loads((folder / "style.json").read_text(encoding="utf-8"))
        self.picture, code = given["picture"], folder / "style.py"
        self.code = load_code(code, SAVED) if code.is_file() else None

    def improve(self, stage: Stage) -> None:
        if hasattr(self.code, "improve"):
            call(self.code.improve, stage, whose=SAVED)

    def before_picture(self, stage: Stage, frame: int) -> None:
        scene, picture = bpy.context.scene, self.picture
        scene.view_settings.view_transform = picture["view"]
        scene.view_settings.look = picture["contrast"]
        scene.view_settings.exposure = picture["exposure"]
        if not picture["reflections"]:  # a shot may also turn them off by itself
            scene.eevee.use_raytracing = False
        if hasattr(self.code, "before_picture"):
            call(self.code.before_picture, stage, frame, whose=SAVED)

    def shown(self, frame: int) -> int:
        """The picture that is really seen: in stop motion, several in a row are the same."""
        return frame - (frame - 1) % self.picture["hold"]


def set_render(engine: str, width: int, height: int, percent: int, samples: int) -> None:
    scene = bpy.context.scene
    render = scene.render
    render.resolution_x, render.resolution_y = width, height
    render.resolution_percentage = percent
    render.fps = FPS
    render.use_persistent_data = True
    render.image_settings.file_format = "PNG"
    scene.view_settings.look = "AgX - Medium High Contrast"
    if engine == "cycles":
        render.engine = "CYCLES"
        scene.cycles.samples = samples
        scene.cycles.use_denoising = True
        scene.cycles.transparent_max_bounces = 48
    else:
        render.engine = "BLENDER_EEVEE"
        scene.eevee.taa_render_samples = samples
        scene.eevee.use_raytracing = True


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan", type=Path, required=True, help="the shot list, as JSON")
    parser.add_argument("--shot", required=True, help="such as shot-01")
    parser.add_argument("--kit", type=Path, required=True)
    parser.add_argument("--style", choices=STYLES, default="realistic")
    parser.add_argument("--assets", type=Path, default=Path("assets"), help="downloaded models")
    parser.add_argument("--ready", type=Path, required=True, help="where prepared models are kept")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--code", type=Path, help="Claude's work on these scenes")
    parser.add_argument("--saved-style", type=Path, help="how the series looks, after that work")
    parser.add_argument("--frames", type=int, nargs="+", help="only these; all if left out")
    parser.add_argument("--quick", action="store_true", help="one picture, for a storyboard")
    parser.add_argument("--check", action="store_true", help="look for mistakes, without pictures")
    parser.add_argument("--engine", choices=("eevee", "cycles"), default="eevee")
    parser.add_argument("--percent", type=int, default=100)
    parser.add_argument("--samples", type=int, default=64)
    options = parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])

    plan = json.loads(options.plan.read_text(encoding="utf-8"))
    shot = next(shot for shot in plan["shots"] if shot["name"] == options.shot)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    stage = Stage(
        plan,
        shot,
        options.kit.resolve(),
        options.style,
        options.assets.resolve(),
        options.ready.resolve(),
    )
    if options.quick:
        stage.wanted = options.frames[0]
    code = load_code(options.code)
    stage.film()
    stage.animate()
    if hasattr(code, "improve"):
        call(code.improve, stage)
    saved = SavedStyle(options.saved_style) if options.saved_style else None
    if saved:
        saved.improve(stage)
    # One or two pictures cannot be seen.
    few = 0 if options.quick else FPS / 12
    mistakes = [what for what, frames in stage.mistakes.items() if len(frames) > few]
    for mistake in mistakes:
        print(f"MISTAKE: {mistake} ({len(stage.mistakes[mistake])} pictures)", flush=True)
    options.out.mkdir(parents=True, exist_ok=True)
    (options.out / "mistakes.json").write_text(json.dumps(mistakes), encoding="utf-8")

    def get_ready(frame: int) -> None:
        bpy.context.scene.frame_set(frame)
        for actor in stage.actors.values():
            actor.before_render()
        if hasattr(code, "before_picture"):
            call(code.before_picture, stage, frame)
        if saved:  # last, so that every video of the series ends up with the same colors
            saved.before_picture(stage, frame)

    if options.check:
        if code or saved:
            get_ready(1)
        return
    set_render(options.engine, 1080, 1920, options.percent, options.samples)
    scene = bpy.context.scene
    scene.frame_start, scene.frame_end = 1, shot["frames"]
    for frame in options.frames or range(1, shot["frames"] + 1):
        picture = options.out / f"frame_{frame:04}.png"
        if picture.is_file():
            continue  # made before an interruption
        shown = saved.shown(frame) if saved else frame
        get_ready(shown)
        new = options.out / f"new_{frame:04}.png"
        scene.render.filepath = str(new)
        same = options.out / f"frame_{shown:04}.png"
        if shown != frame and same.is_file():
            shutil.copyfile(same, new)
        else:
            bpy.ops.render.render(write_still=True)
        note_places(stage, frame, options.out)
        new.replace(picture)  # a picture with its final name is always complete


if __name__ == "__main__":
    try:
        main()
    except Exception as error:  # the app shows this line to the owner
        traceback.print_exc()
        print(f"SHOT STOPPED: {error or type(error).__name__}", flush=True)
        sys.exit(1)
