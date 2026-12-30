"""What moves in a shot: things and toys made of joints, and people with a real skeleton.

Both take the same poses, written by a kit's `moves.py`: a joint, then what changes. Runs inside
Blender.
"""

import math
from collections.abc import Callable

import bpy
from mathutils import Euler, Matrix, Vector

Pose = dict[str, float]


def by_joint(pose: Pose) -> dict[str, dict[str, float]]:
    changes: dict[str, dict[str, float]] = {}
    for channel, value in pose.items():
        joint, what = channel.split(".")
        changes.setdefault(joint, {})[what] = value
    return changes


# A place for a hand: a point, the way the palm faces, and the way the fingers point.
Touch = tuple[Vector, Vector, Vector]


def moved(touch: Touch, place: Matrix) -> Touch:
    turn = place.to_3x3()
    return place @ touch[0], turn @ touch[1], turn @ touch[2]


def axes(palm: Vector, fingers: Vector) -> Matrix:
    """The turn of a hand whose palm and fingers face these ways."""
    fingers = fingers.normalized()
    palm = (palm - fingers * palm.dot(fingers)).normalized()
    return Matrix((fingers, palm, fingers.cross(palm))).transposed()


class Actor:
    """A thing or a toy. Each joint is an object, and `focus` says where a camera can look."""

    is_person = False

    def __init__(self, root, joints, size: float, focus, face: Callable | None = None):
        self.root, self.joints, self.size, self.focus, self.face = root, joints, size, focus, face
        self.is_person = "head" in joints
        self.shown: Pose = {}
        self.place = Matrix.Identity(4)
        # How a hand takes hold of it, from its pose: see `Touch`.
        self.hold: Callable[[Pose], Touch] | None = None
        self.rest = {name: joint.location.copy() for name, joint in joints.items()}

    def apply(self, pose: Pose, frame: int | None) -> None:
        if self.face:
            pose = self.face(self, dict(pose))
        self.shown = pose
        for name, change in by_joint(pose).items():
            if name not in self.joints:  # a toy has no toes, and its hands do not reach
                continue
            joint, change = self.joints[name], dict(change)
            turns = [change.pop(axis, 0.0) for axis in ("rx", "ry", "rz")]
            moves = [change.pop(axis, 0.0) for axis in ("dx", "dy", "dz")]
            joint.location = self.rest[name] + Vector(moves)
            joint.rotation_euler = [math.radians(turn) for turn in turns]
            size = 1 - change.pop("small", 0.0)
            joint.scale = [change.pop(axis, 1.0) * size for axis in ("sx", "sy", "sz")]
            for key, value in change.items():
                block = joint.data.shape_keys.key_blocks[key]
                block.value = value
                if frame is not None:
                    block.keyframe_insert("value", frame=frame)
            for child in joint.children:
                if child.type == "LIGHT":
                    child.data["full"] = child.data.get("full", child.data.energy)
                    child.data.energy = child.data["full"] * size**1.5
                    if frame is not None:
                        child.data.keyframe_insert("energy", frame=frame)
            if frame is not None:
                for path in ("location", "rotation_euler", "scale"):
                    joint.keyframe_insert(path, frame=frame)

    def touch(self, _name: str) -> Touch | None:
        return moved(self.hold(self.shown), self.place) if self.hold else None

    def problems(self) -> list[str]:
        return []

    def point(self, part: str) -> Vector:
        joint, point = self.focus[part]
        return self.joints[joint].matrix_world @ Vector(point)

    def before_render(self) -> None:
        """For what must be worked out again for each picture, such as cloth."""


# The joints of a pose, and what each of them hangs from.
THUMB_OPEN = 13  # degrees between a relaxed thumb and the fingers
TREE = {
    "hips": None,
    "spine": "hips",
    "head": "spine",
    **{f"upper_{s}": "spine" for s in "lr"},
    **{f"fore_{s}": f"upper_{s}" for s in "lr"},
    **{f"hand_{s}": f"fore_{s}" for s in "lr"},
    **{f"thigh_{s}": "hips" for s in "lr"},
    **{f"shin_{s}": f"thigh_{s}" for s in "lr"},
    **{f"foot_{s}": f"shin_{s}" for s in "lr"},
    **{f"toe_{s}": f"foot_{s}" for s in "lr"},
}
DOWN = Vector((0, 0, -1))


class Figure:
    """A person with a real skeleton. `bones` tells which bones follow each joint.

    A pose starts from someone who stands with the arms down. Skeletons are made with the arms
    out, so each limb first gets a fixed turn that brings it to that position.
    """

    is_person = True

    def __init__(
        self,
        root,
        rig,
        bones: dict,
        fingers: dict,
        focus: dict,
        floor: list[tuple[str, Vector]],
        touches: dict[str, tuple[str, Vector, Vector, Vector]],
        twists: dict[str, str],
    ):
        """`floor` has the points that can rest on the floor, each with its bone.

        `touches` has the places for a hand: a bone, then a `Touch` when the person is at rest.
        `twists` has the bone of each forearm that shares the twist of the wrist.
        """
        self.root, self.rig, self.focus = root, rig, focus
        self.size = 1.8
        self.close = 0.70  # a real head is smaller than the head of a toy
        self.rest = {bone.name: bone.matrix_local.copy() for bone in rig.data.bones}
        self.order = [bone.name for bone in rig.data.bones]  # parents come first
        self.parent = {b.name: b.parent.name if b.parent else None for b in rig.data.bones}
        self.floor, self.touches = floor, touches
        self.twists = {bone: side for side, bone in twists.items()}
        self.place = Matrix.Identity(4)  # where the person is, set by the stage
        self.others: Callable[[str], Touch | None] = lambda _name: None
        self.gaps: dict[str, float] = {}  # how far each hand is from what it should touch
        self.follows = {}  # bone: the joint above, the joint, and how far it is between the two
        for joint, names in bones.items():
            above = TREE[joint]
            for number, name in enumerate(names, 1):
                # A back bends along its bones; toes lie side by side.
                part = 1 if joint.startswith("toe") else number / len(names)
                self.follows[name] = (above, joint, part)
        self.hips = bones["hips"][0]
        self.first = {joint: names[0] for joint, names in bones.items()}
        self.neutral = self._arms_down(bones)
        self.fingers = self._finger_axes(fingers)
        self.thumbs = self._close_thumbs(fingers)
        self.palms = {side: self._palm(bones, fingers, side) for side in "lr"}
        for bone in rig.pose.bones:
            bone.rotation_mode = "QUATERNION"

    def at(self, bone: str) -> Vector:
        return self.rest[bone].to_translation()

    def _arms_down(self, bones: dict) -> dict[str, Matrix]:
        neutral = {}
        for side in "lr":
            for limb in (("upper", "fore"), ("thigh", "shin")):
                turn = Matrix.Identity(3)
                chain = [bones[f"{joint}_{side}"][0] for joint in limb]
                end = bones[f"{'hand' if limb[0] == 'upper' else 'foot'}_{side}"][0]
                for joint, start, stop in zip(limb, chain, [chain[1], end], strict=True):
                    way = turn @ (self.at(stop) - self.at(start))
                    turn = way.rotation_difference(DOWN).to_matrix() @ turn
                    neutral[f"{joint}_{side}"] = turn
            neutral[f"hand_{side}"] = neutral[f"fore_{side}"]
        return neutral

    def _finger_axes(self, fingers: dict) -> dict[str, tuple[Vector, float]]:
        axes = {}
        for hand in fingers.values():
            across = (self.at(hand[-1][0]) - self.at(hand[1][0])).normalized()
            for number, chain in enumerate(hand):
                way = self.at(chain[1]) - self.at(chain[0])
                bent = Matrix.Rotation(0.5, 3, across) @ way
                axis = across if bent.z < way.z else -across
                share = (0.30, 0.48, 0.55, 0.60, 0.66)[number]
                for part, bone in enumerate(chain):
                    axes[bone] = (axis, share * (1.0, 1.15, 0.8)[part])
        return axes

    def _close_thumbs(self, fingers: dict) -> dict[str, Matrix]:
        """Brings each thumb beside the hand. Models are made with it wide open, to dress them."""
        turns = {}
        for hand in fingers.values():
            thumb = self.at(hand[0][1]) - self.at(hand[0][0])
            finger = self.at(hand[2][1]) - self.at(hand[2][0])
            close = max(0.0, thumb.angle(finger) - math.radians(THUMB_OPEN))
            turns[hand[0][0]] = Matrix.Rotation(close, 3, thumb.cross(finger))
        return turns

    def _palm(self, bones: dict, fingers: dict, side: str) -> tuple[Vector, Matrix]:
        """The middle of the palm, and the turn of the hand, when the person is at rest."""
        wrist = self.at(bones[f"hand_{side}"][0])
        knuckles = [self.at(finger[0]) for finger in fingers[side][1:]]
        middle = (knuckles[1] + knuckles[2]) / 2
        across = knuckles[-1] - knuckles[0]
        faces = (middle - wrist).cross(across).normalized()
        faces = faces if faces.z < 0 else -faces  # the palms face down at rest
        return wrist.lerp(middle, 0.72) + faces * 0.026, axes(faces, middle - wrist)

    def _solve(self, turns: dict, changes: dict, move: Vector) -> None:
        """Works out where every bone is, in the space of the root."""
        world: dict[str | None, Matrix] = {None: Matrix.Identity(3)}
        spot: dict[str, Vector] = {}
        for name in self.order:
            parent = self.parent[name]
            if name in self.follows:
                above, joint, part = self.follows[name]
                full = turns[joint]
                if part < 1:
                    start, end = turns[above].to_quaternion(), full.to_quaternion()
                    full = start.slerp(end, part).to_matrix()
                world[name] = full @ self.neutral.get(joint, Matrix.Identity(3))
            elif name in self.fingers:
                axis, share = self.fingers[name]
                side = "l" if self.at(name).x > 0 else "r"
                angle = math.radians(changes.get(f"grip_{side}", {}).get("rx", 14.0) * share)
                world[name] = world[parent] @ Matrix.Rotation(angle, 3, axis)
                if name in self.thumbs:
                    world[name] = world[name] @ self.thumbs[name]
            elif name in self.twists:
                world[name] = turns.get(f"twist_{self.twists[name]}", world[parent])
            else:
                world[name] = world[parent]
            here = self.at(name)
            if parent:
                here = spot[parent] + world[parent] @ (here - self.at(parent))
            spot[name] = here + move if name == self.hips else here
        self.world, self.spot = world, spot

    def now(self, bone: str, point: Vector) -> Vector:
        """Where a point of the body is now, in the space of the root."""
        return self.spot[bone] + self.world[bone] @ (point - self.at(bone))

    def apply(self, pose: Pose, frame: int | None) -> None:
        changes = by_joint(pose)
        turns: dict[str | None, Matrix] = {None: Matrix.Identity(3)}
        for joint, above in TREE.items():
            change = changes.get(joint, {})
            angles = [math.radians(change.get(axis, 0.0)) for axis in ("rx", "ry", "rz")]
            turns[joint] = turns[above] @ Euler(angles).to_matrix()
        change = changes.get("hips", {})
        move = Vector((change.get("dx", 0.0), change.get("dy", 0.0), 0.0))
        self._solve(turns, changes, move)
        # Bodies differ, so the height of the hips is not taken from the pose: the lowest point of
        # the feet and knees is exactly on the floor.
        move.z = -min(self.now(bone, point).z for bone, point in self.floor)
        self._solve(turns, changes, move)
        self.gaps = {}
        for side in "rl":  # the left hand may lie on the right one
            for target, part in changes.get(f"reach_{side}", {}).items():
                if part > 0.001:
                    self._reach(side, target, min(1.0, part), turns)
                    self._solve(turns, changes, move)
        for name in self.order:
            rest, parent = self.rest[name].to_3x3(), self.parent[name]
            local = rest.inverted() @ self.world[parent].inverted() @ self.world[name] @ rest
            bone = self.rig.pose.bones[name]
            bone.rotation_quaternion = local.to_quaternion()
            if name == self.hips:
                bone.location = rest.inverted() @ move
                if frame is not None:
                    bone.keyframe_insert("location", frame=frame)
            moves = name in self.follows or name in self.fingers or name in self.twists
            if frame is not None and moves:
                bone.keyframe_insert("rotation_quaternion", frame=frame)
        self.look(changes.get("face", {}), frame)

    def touch(self, name: str) -> Touch | None:
        """A place of this person that a hand can touch, in the space of the scene."""
        found = self._touch(name)
        return found and moved(found, self.place)

    def _touch(self, name: str) -> Touch | None:
        if name in self.touches:
            bone, point, palm, fingers = self.touches[name]
            turn = self.world[bone]
            return self.now(bone, point), turn @ palm, turn @ fingers
        part, _, side = name.rpartition("_")
        if part == "hand":  # the other hand, laid over this one
            middle, rest = self.palms[side]
            turn = self.world[self.first[f"hand_{side}"]] @ rest
            fingers, palm = turn.col[0], turn.col[1]
            spot = self.now(self.first[f"hand_{side}"], middle) - palm * 0.058
            return spot, palm, Vector((-fingers.x, fingers.y, fingers.z))
        if part == "wrist":  # held from above, the fingers around it
            elbow = self.spot[self.first[f"fore_{side}"]]
            wrist = self.spot[self.first[f"hand_{side}"]]
            along = (wrist - elbow).normalized()
            up = (Vector((0, 0, 1)) - along * along.z).normalized()
            inward = up.cross(along) * (1 if side == "r" else -1)
            spot = elbow.lerp(wrist, 0.86) + up * 0.030
            return spot, -up, inward * 0.85 - along * 0.55
        return None

    def _reach(self, side: str, target: str, part: float, turns: dict) -> None:
        """Bends an arm so that the palm comes to a place, as far as the arm is long."""
        found = self._touch(target)
        if not found:
            found = self.others(target)
            if not found:
                return
            found = moved(found, self.place.inverted())
        goal, palm_way, finger_way = found
        upper, fore, hand = (self.first[f"{joint}_{side}"] for joint in ("upper", "fore", "hand"))
        palm, rest = self.palms[side]
        aim = (axes(palm_way, finger_way) @ rest.inverted()).to_quaternion()
        turn = self.world[hand].to_quaternion().slerp(aim, part).to_matrix()
        goal = self.now(hand, palm).lerp(goal, part)
        wrist = goal - turn @ (palm - self.at(hand))

        shoulder, elbow, end = self.spot[upper], self.spot[fore], self.spot[hand]
        one, two = (elbow - shoulder).length, (end - elbow).length
        way = wrist - shoulder
        far = max(abs(one - two) + 0.03, min((one + two) * 0.997, way.length))
        way = way.normalized()
        self.gaps[f"{side} {target}"] = (shoulder + way * far - wrist).length if part > 0.97 else 0
        outward = Vector((0.45 if side == "l" else -0.45, 0.35, -1.0))
        bend = (elbow - shoulder).lerp(outward.normalized() * one, 0.75 * part)
        bend = (bend - way * bend.dot(way)).normalized()
        along = (one * one - two * two + far * far) / (2 * far)
        new = shoulder + way * along + bend * math.sqrt(max(0.0, one * one - along * along))
        first = (elbow - shoulder).rotation_difference(new - shoulder).to_matrix()
        first = first @ self.world[upper]
        second = (end - elbow).rotation_difference(shoulder + way * far - new).to_matrix()
        second = second @ self.world[fore]
        # The wrist can bend, but it cannot turn: the forearm turns with the hand.
        axis = (shoulder + way * far - new).normalized()
        twist = (turn @ second.inverted()).to_quaternion()
        angle = 2 * math.atan2(Vector((twist.x, twist.y, twist.z)).dot(axis), twist.w)
        angle = (angle + math.pi) % (2 * math.pi) - math.pi
        half = Matrix.Rotation(angle * 0.45, 3, axis) @ second
        turns[f"twist_{side}"] = Matrix.Rotation(angle * 0.85, 3, axis) @ second
        for joint, now in (("upper", first), ("fore", half), ("hand", turn)):
            name = f"{joint}_{side}"
            turns[name] = now @ self.neutral[name].inverted()

    def problems(self) -> list[str]:
        """What is wrong with this pose, in plain words."""
        found = []
        for what, gap in self.gaps.items():
            side, target = what.split(" ")
            if gap > 0.05:
                hand = "left" if side == "l" else "right"
                place = target.removeprefix("their_").split("_")[0]
                found.append(f"the {hand} hand does not reach the {place}")
        return found

    def look(self, face: dict[str, float], frame: int | None) -> None:
        """Moves the eyes, if they can move."""

    def bone_matrix(self, bone: str) -> Matrix:
        """How a bone has moved from its rest, in the space of the root."""
        return self.rig.pose.bones[bone].matrix @ self.rest[bone].inverted()

    def point(self, part: str) -> Vector:
        bone, point = self.focus[part]
        moved = self.bone_matrix(bone) @ Vector(point) if bone else Vector(point)
        return self.root.matrix_world @ moved

    def before_render(self) -> None:
        """For what must be worked out again for each picture, such as cloth."""


def shade_smooth(thing: bpy.types.Object) -> None:
    thing.data.polygons.foreach_set("use_smooth", [True] * len(thing.data.polygons))


def hang_on(thing: bpy.types.Object, rig: bpy.types.Object, bone: str | None = None) -> None:
    """Makes a mesh follow a skeleton: all of it one bone, or each point its own weights."""
    if any(modifier.type == "REMESH" for modifier in thing.modifiers):
        raise ValueError(f"{thing.name}: apply its remesh first, because it forgets the bones")
    if bone:
        thing.vertex_groups.clear()
        group = thing.vertex_groups.new(name=bone)
        group.add(range(len(thing.data.vertices)), 1.0, "REPLACE")
    thing.parent = rig
    follow = thing.modifiers.new("skeleton", "ARMATURE")
    follow.object = rig
    follow.use_deform_preserve_volume = True
