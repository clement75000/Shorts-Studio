"""Modelling tools shared by every kit. Runs inside Blender, with Blender's own Python."""

import math
from collections.abc import Sequence

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector


def surface(
    name: str,
    color: Sequence[float],
    roughness: float = 0.8,
    metallic: float = 0.0,
    relief: float = 0.0,
    grain: float = 20.0,
    variation: float = 0.0,
    glow: float = 0.0,
    softness: float = 0.0,
) -> bpy.types.Material:
    """A material without picture files. `relief` and `variation` add small irregularities."""
    if name in bpy.data.materials:
        return bpy.data.materials[name]
    material = bpy.data.materials.new(name)
    nodes, links = material.node_tree.nodes, material.node_tree.links
    shader = nodes["Principled BSDF"]
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Roughness"].default_value = roughness
    shader.inputs["Metallic"].default_value = metallic
    material.diffuse_color = (*color, 1)
    if softness:  # light that enters skin or wax
        shader.inputs["Subsurface Weight"].default_value = softness
        shader.inputs["Subsurface Radius"].default_value = (0.03, 0.012, 0.006)
    if glow:
        shader.inputs["Emission Color"].default_value = (*color, 1)
        shader.inputs["Emission Strength"].default_value = glow
    if relief or variation:
        where = nodes.new("ShaderNodeTexCoord")
        noise = nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = grain
        noise.inputs["Detail"].default_value = 5
        links.new(where.outputs["Object"], noise.inputs["Vector"])
        if relief:
            bump = nodes.new("ShaderNodeBump")
            bump.inputs["Strength"].default_value = relief
            bump.inputs["Distance"].default_value = 0.02
            links.new(noise.outputs["Fac"], bump.inputs["Height"])
            links.new(bump.outputs["Normal"], shader.inputs["Normal"])
        if variation:
            ramp = nodes.new("ShaderNodeValToRGB")
            dark, light = ramp.color_ramp.elements
            dark.position, light.position = 0.3, 0.7
            dark.color = (*(c * (1 - variation) for c in color), 1)
            light.color = (*(min(1, c * (1 + variation)) for c in color), 1)
            links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
            links.new(ramp.outputs["Color"], shader.inputs["Base Color"])
    return material


def light_beam(name: str, color: Sequence[float], strength: float) -> bpy.types.Material:
    """A faint glow that lets everything behind it show, for round shafts of light.

    It fades toward the sides of the shaft, and along it as its "fade" color says, so that no edge
    can be seen.
    """
    material = bpy.data.materials.new(name)
    nodes, links = material.node_tree.nodes, material.node_tree.links
    nodes.clear()
    glow, clear = nodes.new("ShaderNodeEmission"), nodes.new("ShaderNodeBsdfTransparent")
    both, out = nodes.new("ShaderNodeAddShader"), nodes.new("ShaderNodeOutputMaterial")
    glow.inputs["Color"].default_value = (*color, 1)
    side, along = nodes.new("ShaderNodeLayerWeight"), nodes.new("ShaderNodeAttribute")
    along.attribute_name = "fade"
    middle = nodes.new("ShaderNodeMath")
    middle.operation, middle.inputs[0].default_value = "SUBTRACT", 1.0
    links.new(side.outputs["Facing"], middle.inputs[1])
    last = middle
    for factor in (middle.outputs[0], along.outputs["Fac"], strength):
        times = nodes.new("ShaderNodeMath")
        times.operation = "MULTIPLY"
        links.new(last.outputs[0], times.inputs[0])
        if isinstance(factor, float):
            times.inputs[1].default_value = factor
        else:
            links.new(factor, times.inputs[1])
        last = times
    links.new(last.outputs[0], glow.inputs["Strength"])
    links.new(glow.outputs[0], both.inputs[0])
    links.new(clear.outputs[0], both.inputs[1])
    links.new(both.outputs[0], out.inputs["Surface"])
    material.surface_render_method = "BLENDED"
    return material


class Shape:
    """Collects simple rounded shapes into one mesh."""

    def __init__(self, name: str):
        self.name = name
        self.materials: list[bpy.types.Material] = []
        self.bm = bmesh.new()

    def _finish(self, verts, material, smooth: bool = True) -> None:
        if material not in self.materials:
            self.materials.append(material)
        index = self.materials.index(material)
        for face in {face for vert in verts for face in vert.link_faces}:
            face.material_index = index
            face.smooth = smooth

    def ball(self, center, radii, material, turn=(0, 0, 0), detail: int = 24) -> None:
        radii = (radii,) * 3 if isinstance(radii, int | float) else radii
        angles = Euler([math.radians(angle) for angle in turn]).to_matrix().to_4x4()
        matrix = Matrix.Translation(center) @ angles @ Matrix.Diagonal((*radii, 1))
        verts = bmesh.ops.create_uvsphere(
            self.bm, u_segments=detail, v_segments=detail // 2, radius=1, matrix=matrix
        )["verts"]
        self._finish(verts, material)

    def limb(self, start, end, radius, material, end_radius=None, sides: int = 20) -> None:
        """A tube with round ends."""
        start, end = Vector(start), Vector(end)
        end_radius = radius if end_radius is None else end_radius
        axis = end - start
        turn = axis.to_track_quat("Z", "Y").to_matrix().to_4x4()
        profile = []
        for i in range(6):
            a = math.pi / 2 * i / 5
            profile.append((radius * math.sin(a), -radius * math.cos(a)))
        for i in range(6):
            a = math.pi / 2 * i / 5
            profile.append((end_radius * math.cos(a), axis.length + end_radius * math.sin(a)))
        self.turned(profile, material, matrix=Matrix.Translation(start) @ turn, sides=sides)

    def turned(self, profile, material, oval=1.0, matrix=None, sides=28, flutes=0, depth=0.0):
        """A shape turned around an axis, from (radius, height) pairs. `oval` flattens it.

        `flutes` cuts that many grooves, for columns and folds of cloth.
        """
        matrix = matrix or Matrix.Identity(4)
        rings = []
        for radius, height in profile:
            ring = []
            for i in range(sides):
                a = 2 * math.pi * i / sides
                r = radius * (1 - depth * (0.5 - 0.5 * math.cos(a * flutes))) if flutes else radius
                point = Vector((r * math.cos(a), r * math.sin(a) * oval, height))
                ring.append(self.bm.verts.new(matrix @ point))
            rings.append(ring)
        for low, high in zip(rings, rings[1:], strict=False):
            for i in range(sides):
                j = (i + 1) % sides
                self.bm.faces.new((low[i], low[j], high[j], high[i]))
        self.bm.faces.new(list(reversed(rings[0])))
        self.bm.faces.new(rings[-1])
        self._finish([vert for ring in rings for vert in ring], material)

    def box(self, center, size, material, bevel=0.02, turn=(0, 0, 0)) -> None:
        angles = Euler([math.radians(angle) for angle in turn]).to_matrix().to_4x4()
        matrix = Matrix.Translation(center) @ angles @ Matrix.Diagonal((*size, 1))
        verts = bmesh.ops.create_cube(self.bm, size=1, matrix=matrix)["verts"]
        if bevel:
            edges = list({edge for vert in verts for edge in vert.link_edges})
            made = bmesh.ops.bevel(
                self.bm, geom=edges, offset=bevel, segments=3, profile=0.5, affect="EDGES"
            )
            verts = [vert for vert in verts if vert.is_valid] + made["verts"]
        self._finish(verts, material, False)

    def cord(self, points, radii, material, closed=False, flat=1.0, sides: int = 12) -> None:
        """A tube along points. `flat` below 1 makes a band. `radii` is one or one per point."""
        points = [Vector(point) for point in points]
        count = len(points)
        radii = [radii] * count if isinstance(radii, int | float) else radii
        rings = []
        up = Vector((0, 0, 1))
        for i, point in enumerate(points):
            before = points[i - 1] if i or closed else point
            after = points[(i + 1) % count] if i < count - 1 or closed else point
            along = (after - before).normalized()
            side = along.cross(up)
            side = side.normalized() if side.length > 0.01 else Vector((1, 0, 0))
            normal = side.cross(along).normalized()
            ring = []
            for k in range(sides):
                a = 2 * math.pi * k / sides
                offset = side * math.cos(a) * flat + normal * math.sin(a)
                ring.append(self.bm.verts.new(point + offset * radii[i]))
            rings.append(ring)
        pairs = list(zip(rings, rings[1:], strict=False)) + ([(rings[-1], rings[0])] * closed)
        for low, high in pairs:
            for k in range(sides):
                j = (k + 1) % sides
                self.bm.faces.new((low[k], low[j], high[j], high[k]))
        if not closed:
            self.bm.faces.new(list(reversed(rings[0])))
            self.bm.faces.new(rings[-1])
        self._finish([vert for ring in rings for vert in ring], material)

    def sheet(self, rows, material) -> None:
        """A surface through rows of points, for cloth."""
        grid = [[self.bm.verts.new(point) for point in row] for row in rows]
        for low, high in zip(grid, grid[1:], strict=False):
            for i in range(len(low) - 1):
                self.bm.faces.new((low[i], low[i + 1], high[i + 1], high[i]))
        self._finish([vert for row in grid for vert in row], material)

    def mesh(self) -> bpy.types.Mesh:
        bmesh.ops.recalc_face_normals(self.bm, faces=self.bm.faces)
        mesh = bpy.data.meshes.new(self.name)
        self.bm.to_mesh(mesh)
        self.bm.free()
        for material in self.materials:
            mesh.materials.append(material)
        return mesh

    def item(self, parent=None, location=(0, 0, 0), thickness=0.0) -> bpy.types.Object:
        """Adds the shape to the scene. `thickness` is for cloth made with `sheet`."""
        thing = put(self.mesh(), location, parent)
        if thickness:
            solid = thing.modifiers.new("thickness", "SOLIDIFY")
            solid.thickness = thickness
        return thing


def put(mesh, location=(0, 0, 0), parent=None, turn=0.0, name=None) -> bpy.types.Object:
    """Adds an object. Objects that share a mesh use its memory only once."""
    thing = bpy.data.objects.new(name or (mesh.name if mesh else "joint"), mesh)
    thing.location = location
    thing.rotation_euler = (0, 0, turn)
    thing.parent = parent
    bpy.context.scene.collection.objects.link(thing)
    return thing


def lamp(kind: str, location, target, color, energy: float, **settings) -> bpy.types.Object:
    data = bpy.data.lights.new("light", kind)
    data.color, data.energy = color, energy
    for name, value in settings.items():
        setattr(data, name, value)
    light = bpy.data.objects.new("light", data)
    light.location = location
    direction = Vector(target) - Vector(location)
    light.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.collection.objects.link(light)
    return light
