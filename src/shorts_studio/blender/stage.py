"""Builds one shot of a shot list, and renders it. Runs inside Blender.

It knows cameras and time, but nothing about a concept: the places, models and movements come from
the concept's kit folder, which has `places.py`, `models.py` and `moves.py`.

    blender --background --python stage.py -- --plan shots.json --shot shot-01 --kit KIT --out DIR
"""

import argparse
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

FPS = 24
SENSOR = 36.0  # millimeters, along the height of the picture
LENS = 50.0
VIEW = SENSOR / LENS  # height seen at one meter
# How much the picture shows from top to bottom, in meters, and how blurred the rest is.
HEIGHTS = {"detail": 0.74, "close": 0.98, "medium": 1.95, "wide": 4.4}
APERTURES = {"detail": 2.8, "close": 2.0, "medium": 1.4, "wide": 0.9}
PARTS = {"detail": "face", "close": "face", "medium": "body", "wide": "body"}
HAND_ACTIONS = {"grab", "pull"}
PITCHES = {"floor": 0.0, "eye": 4.0, "high": 42.0}
# Sides from which the camera tries to look, best first, in degrees from the front.
SIDES = (22, -22, 38, -38, 8, -8, 55, -55, 72, -72, 90, -90, 108, -108, 130, -130, 160, -160, 180)


class Stage:
    def __init__(self, plan: dict, shot: dict, kit: Path):
        sys.path[:0] = [str(kit), str(Path(__file__).parent)]
        import models
        import moves
        import places

        self.models, self.moves = models, moves
        self.shot = shot
        self.frames = shot["frames"]
        self.seconds = self.frames / FPS
        number = plan["shots"].index(shot)
        kinds = {member["id"]: member["model"] for member in plan["cast"]}
        place = places.PLACES[shot["place"]]
        self.spots = place.spots
        place.build()
        place.light[shot["light"]]()
        self.members = {member["id"]: member for member in shot["cast"]}
        self.kinds = kinds
        self.before = {}
        self.actors = {}
        for name in self.members:
            earlier = [
                member["action"]
                for other in plan["shots"][:number]
                for member in other["cast"]
                if member["id"] == name
            ]
            self.before[name] = moves.last_state(earlier)
            self.actors[name] = models.MODELS[kinds[name]](name)
            self.actors[name].root["cast"] = name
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
        if self.members[name]["action"] not in self.moves.TRAVELS or start == goal:
            return start, 0.0
        done, left = self.moves.travel((goal - start).length, t, self.seconds)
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

    def set_pose(self, name: str, t: float, frame: int | None = None) -> None:
        actor, member = self.actors[name], self.members[name]
        spot, far = self.where(name, t)
        look = self.facing(name)
        actor.root.location = spot
        yaw = math.atan2(look.x, -look.y)
        actor.root.rotation_euler = (0, 0, yaw + math.radians(self.turn[name] * 0.52))
        pose = self.moves.pose(
            self.kinds[name], member["action"], t, self.seconds, self.before[name], far
        )
        pose = dict(pose)
        if self.turn[name] and "head" in actor.joints:
            turned = pose.get("head.rz", 0) * 0.6 + self.turn[name] * 0.25
            pose["head.rz"] = max(-48.0, min(48.0, turned))
        self._apply(actor, self.models.show_face(actor, pose), frame)
        if frame is not None:
            actor.root.keyframe_insert("location", frame=frame)
            actor.root.keyframe_insert("rotation_euler", frame=frame)

    def _apply(self, actor, pose: dict[str, float], frame: int | None) -> None:
        for joint in actor.joints.values():
            if "rest" not in joint:
                joint["rest"] = tuple(joint.location)
        changes: dict[str, dict[str, float]] = {}
        for channel, value in pose.items():
            name, what = channel.split(".")
            changes.setdefault(name, {})[what] = value
        for name, change in changes.items():
            joint = actor.joints[name]
            rest = joint["rest"]
            turns = (change.pop("rx", 0.0), change.pop("ry", 0.0), change.pop("rz", 0.0))
            joint.location = [
                r + change.pop(d, 0.0) for r, d in zip(rest, ("dx", "dy", "dz"), strict=True)
            ]
            joint.rotation_euler = [math.radians(turn) for turn in turns]
            small = 1 - change.pop("small", 0.0)
            joint.scale = [change.pop(s, 1.0) * small for s in ("sx", "sy", "sz")]
            for key, value in change.items():
                block = joint.data.shape_keys.key_blocks[key]
                block.value = value
                if frame is not None:
                    block.keyframe_insert("value", frame=frame)
            for child in joint.children:
                if child.type == "LIGHT":
                    child.data["full"] = child.data.get("full", child.data.energy)
                    child.data.energy = child.data["full"] * small**1.5
                    if frame is not None:
                        child.data.keyframe_insert("energy", frame=frame)
            if frame is not None:
                for path in ("location", "rotation_euler", "scale"):
                    joint.keyframe_insert(path, frame=frame)

    def animate(self) -> None:
        for frame in range(1, self.frames + 1):
            for name in self.members:
                self.set_pose(name, (frame - 1) / FPS, frame)

    # --- Camera ---

    def focus(self, t: float) -> Vector:
        """The point at which the camera looks."""
        camera = self.shot["camera"]
        target, framing = camera["target"], camera["framing"]
        if target in self.spots:
            low = 0.2 if framing == "detail" else 1.0
            return Vector((*self.spots[target][0], low))
        for name in self.members:
            self.set_pose(name, t)
        bpy.context.view_layer.update()
        actor = self.actors[target]
        part = PARTS[framing]
        if framing == "detail":
            if camera["height"] == "floor":
                part = "feet"
            elif self.members[target]["action"] in HAND_ACTIONS:
                part = "hand"
        joint, point = actor.focus[part]
        spot = actor.joints[joint].matrix_world @ Vector(point)
        partner = self.partner()
        return spot.lerp(self.body(partner), 0.5) if partner else spot

    def body(self, name: str) -> Vector:
        joint, point = self.actors[name].focus["body"]
        return self.actors[name].joints[joint].matrix_world @ Vector(point)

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
        height = HEIGHTS[camera["framing"]] * (1.3 if self.partner() else 1.0)
        distance = height / VIEW
        middle = self.seconds * 0.5
        focus = self.focus(middle)
        look = (
            self.facing(target) if target in self.members else Vector((*self.spots[target][1], 0))
        )
        pitch = math.radians(PITCHES[camera["height"]])
        best = None
        for rank, side in enumerate(SIDES):
            flat = Matrix.Rotation(math.radians(side), 3, "Z") @ look
            way = Vector((flat.x * math.cos(pitch), flat.y * math.cos(pitch), math.sin(pitch)))
            for part in (1.0, 0.8, 0.65):
                eye = focus + way * distance * part
                if camera["height"] == "floor":
                    eye.z = max(0.09, min(0.14, focus.z))
                seen = self._seen(eye, focus, height * part)
                score = seen * 10 - rank * (0.03 if self.partner() else 0.28) - (1 - part) * 7
                if best is None or score > best[0]:
                    best = (score, (eye - focus), side)
        return best[1], best[2]

    def _seen(self, eye: Vector, focus: Vector, height: float) -> float:
        """The part of the target that is not hidden, from 0 to 1. A camera in a wall sees 0."""
        for step in (Vector((0.14, 0, 0)), Vector((0, 0.14, 0)), Vector((0, 0, 0.07))):
            for way in (step, -step):
                if self._hit(eye, eye + way, set()):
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
            return 0.5 * sum(seen) - 0.9 * abs(apart - 0.8)
        return sum(not self._hit(eye, point, own) for point in points) / len(points)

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
        if target in self.members and abs(side) > 45 and "head" in self.actors[target].joints:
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
        first = self.focus(self.seconds * 0.5)
        across = offset.cross(Vector((0, 0, 1))).normalized()
        smooth = None
        for frame in range(1, self.frames + 1):
            t = (frame - 1) / FPS
            part = (frame - 1) / max(1, self.frames - 1) - 0.5
            focus = self.focus(t)
            smooth = focus if smooth is None else smooth.lerp(focus, 0.3)
            base = smooth if camera["move"] == "follow" else first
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
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--frames", type=int, nargs="+", help="only these; all if left out")
    parser.add_argument("--engine", choices=("eevee", "cycles"), default="eevee")
    parser.add_argument("--percent", type=int, default=100)
    parser.add_argument("--samples", type=int, default=64)
    options = parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])

    plan = json.loads(options.plan.read_text(encoding="utf-8"))
    shot = next(shot for shot in plan["shots"] if shot["name"] == options.shot)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    stage = Stage(plan, shot, options.kit.resolve())
    stage.film()
    stage.animate()
    set_render(options.engine, 1080, 1920, options.percent, options.samples)
    scene = bpy.context.scene
    scene.frame_start, scene.frame_end = 1, shot["frames"]
    options.out.mkdir(parents=True, exist_ok=True)
    for frame in options.frames or range(1, shot["frames"] + 1):
        scene.frame_set(frame)
        scene.render.filepath = str(options.out / f"frame_{frame:04}.png")
        bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    main()
