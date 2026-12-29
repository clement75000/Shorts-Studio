"""Builds and renders the one-shot test: a miniature Roman street.

This file runs inside Blender, started by run.py. It is a test of the look and speed, not a
fact-checked reconstruction, and it is not the app's 3D module.
"""

import argparse
import json
import math
import random
import sys
import time
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

FPS = 24
TEXTURE_SIZE = 2048
SAMPLES = {"eevee": 64, "cycles": 128}

# Colors are linear RGB, as Blender expects.
CREAM = (0.72, 0.56, 0.36)
OCHRE = (0.66, 0.33, 0.09)
ROSE = (0.60, 0.25, 0.15)
POMPEII_RED = (0.33, 0.035, 0.02)
TERRACOTTA = (0.50, 0.14, 0.05)
STONE = (0.30, 0.26, 0.23)
WOOD = (0.16, 0.07, 0.03)


# --- Textures and materials -------------------------------------------------------------------


def noise(size: int, roughness: float, seed: int) -> np.ndarray:
    """Seamless cloudy noise between 0 and 1. A higher roughness gives larger shapes."""
    rng = np.random.default_rng(seed)
    fx = np.fft.fftfreq(size)[:, None]
    fy = np.fft.rfftfreq(size)[None, :]
    distance = np.hypot(fx, fy)
    distance[0, 0] = 1
    spectrum = np.fft.rfft2(rng.standard_normal((size, size))) / distance**roughness
    spectrum[0, 0] = 0
    result = np.fft.irfft2(spectrum, (size, size))
    low, high = np.percentile(result, (1, 99))
    return np.clip((result - low) / (high - low), 0, 1).astype(np.float32)


def paving(size: int, cells: int, seed: int) -> tuple[np.ndarray, np.ndarray]:
    """Seamless irregular paving stones: height of the surface, and a shade per stone."""
    rng = np.random.default_rng(seed)
    grid = np.stack(np.meshgrid(np.arange(cells), np.arange(cells), indexing="ij"), -1)
    points = grid + rng.uniform(0.18, 0.82, (cells, cells, 2))
    shades = rng.uniform(0, 1, (cells, cells))
    axis = (np.arange(size) + 0.5) / size * cells
    x, y = np.meshgrid(axis, axis, indexing="ij")
    cx, cy = x.astype(int), y.astype(int)
    nearest = np.full((size, size), 9.0)
    second = np.full((size, size), 9.0)
    shade = np.zeros((size, size))
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            nx, ny = cx + dx, cy + dy
            point = points[nx % cells, ny % cells]
            px = point[..., 0] + (nx - nx % cells)
            py = point[..., 1] + (ny - ny % cells)
            distance = np.hypot(x - px, y - py)
            closer = distance < nearest
            second = np.where(closer, nearest, np.minimum(second, distance))
            shade = np.where(closer, shades[nx % cells, ny % cells], shade)
            nearest = np.where(closer, distance, nearest)
    height = np.clip((second - nearest) / 0.22, 0, 1) ** 0.5
    return height.astype(np.float32), shade.astype(np.float32)


def save_image(name: str, pixels: np.ndarray, folder: Path, is_color: bool) -> bpy.types.Image:
    size = pixels.shape[0]
    image = bpy.data.images.new(name, size, size, alpha=False, is_data=not is_color)
    if pixels.ndim == 2:
        pixels = np.repeat(pixels[..., None], 3, axis=2)
    rgba = np.ones((size, size, 4), np.float32)
    rgba[..., :3] = pixels
    image.pixels.foreach_set(rgba.ravel())
    image.filepath_raw = str(folder / f"{name}.png")
    image.file_format = "PNG"
    image.save()
    return image


def make_textures(folder: Path) -> dict[str, tuple[bpy.types.Image, bpy.types.Image]]:
    """Gray variation maps, tinted by each material, with a height map for the relief."""
    folder.mkdir(parents=True, exist_ok=True)
    clouds = noise(TEXTURE_SIZE, 1.7, 1)
    grain = noise(TEXTURE_SIZE, 0.7, 2)
    stones, shades = paving(TEXTURE_SIZE, 9, 3)
    streaks = np.repeat(noise(TEXTURE_SIZE, 1.1, 4)[:, :1], TEXTURE_SIZE, 1)
    maps = {
        "plaster": (0.72 + 0.28 * clouds, 0.7 * clouds + 0.3 * grain),
        "paving": (
            (0.25 + 0.75 * stones) * (0.62 + 0.38 * shades) * (0.85 + 0.15 * grain),
            0.88 * stones + 0.12 * grain,
        ),
        "clay": (0.55 + 0.3 * clouds + 0.15 * grain, 0.5 * clouds + 0.5 * grain),
        "wood": (0.5 + 0.4 * streaks + 0.1 * grain, streaks),
    }
    return {
        name: (
            save_image(f"{name}_shade", shade, folder, True),
            save_image(f"{name}_height", height, folder, False),
        )
        for name, (shade, height) in maps.items()
    }


def surface(name, color, texture=None, scale=0.3, roughness=0.85, relief=0.3, glow=0.0):
    material = bpy.data.materials.new(name)
    nodes, links = material.node_tree.nodes, material.node_tree.links
    shader = nodes["Principled BSDF"]
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Roughness"].default_value = roughness
    if glow:
        shader.inputs["Emission Color"].default_value = (*color, 1)
        shader.inputs["Emission Strength"].default_value = glow
    if texture:
        place = nodes.new("ShaderNodeTexCoord")
        mapping = nodes.new("ShaderNodeMapping")
        mapping.inputs["Scale"].default_value = (scale,) * 3
        links.new(place.outputs["Object"], mapping.inputs["Vector"])
        outputs = []
        for image in texture:
            node = nodes.new("ShaderNodeTexImage")
            node.image, node.projection, node.projection_blend = image, "BOX", 0.2
            links.new(mapping.outputs["Vector"], node.inputs["Vector"])
            outputs.append(node.outputs["Color"])
        tint = nodes.new("ShaderNodeMix")
        tint.data_type, tint.blend_type = "RGBA", "MULTIPLY"
        tint.inputs["Factor"].default_value = 1
        color_a, color_b = [s for s in tint.inputs if s.type == "RGBA"]
        color_a.default_value = (*color, 1)
        links.new(outputs[0], color_b)
        links.new(next(s for s in tint.outputs if s.type == "RGBA"), shader.inputs["Base Color"])
        bump = nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = relief
        bump.inputs["Distance"].default_value = 0.05
        links.new(outputs[1], bump.inputs["Height"])
        links.new(bump.outputs["Normal"], shader.inputs["Normal"])
    return material


def make_materials(folder: Path) -> dict[str, bpy.types.Material]:
    t = make_textures(folder)
    return {
        "cream": surface("cream", CREAM, t["plaster"], relief=0.25),
        "ochre": surface("ochre", OCHRE, t["plaster"], relief=0.25),
        "rose": surface("rose", ROSE, t["plaster"], relief=0.25),
        "red": surface("red", POMPEII_RED, t["plaster"], relief=0.2, roughness=0.6),
        "roof": surface("roof", TERRACOTTA, t["clay"], scale=0.6),
        "clay": surface("clay", (0.45, 0.17, 0.07), t["clay"], scale=0.8),
        "stone": surface("stone", STONE, t["clay"], scale=0.4),
        "paving": surface("paving", (0.36, 0.31, 0.28), t["paving"], scale=0.17, relief=0.9),
        "wood": surface("wood", WOOD, t["wood"], scale=0.7, roughness=0.7),
        "dark": surface("dark", (0.012, 0.008, 0.008)),
        "cloth": surface("cloth", (0.42, 0.05, 0.03), roughness=0.95),
        "cloth2": surface("cloth2", (0.62, 0.42, 0.18), roughness=0.95),
        "lamp": surface("lamp", (1.0, 0.36, 0.07), glow=2.2),
        "leaf": surface("leaf", (0.035, 0.075, 0.025), t["clay"], scale=0.9, relief=0.8),
        "mountain": surface("mountain", (0.085, 0.075, 0.09), t["clay"], scale=0.05, relief=0.6),
        "smoke": surface("smoke", (0.17, 0.135, 0.135), roughness=1),
        "ash": surface("ash", (0.35, 0.32, 0.31), roughness=1),
        "fire": surface("fire", (1.0, 0.19, 0.025), glow=14),
    }


# --- Models -----------------------------------------------------------------------------------


class Model:
    """Collects simple rounded shapes into one mesh, so the mesh can be instanced."""

    def __init__(self, name: str, materials: dict[str, bpy.types.Material]):
        self.name, self.library, self.used = name, materials, []
        self.bm = bmesh.new()

    def _finish(self, verts, material: str, smooth: bool) -> None:
        if material not in self.used:
            self.used.append(material)
        index = self.used.index(material)
        for face in {f for v in verts for f in v.link_faces}:
            face.material_index = index
            face.smooth = smooth

    def box(self, center, size, material, bevel=0.03, tilt=0.0):
        matrix = (
            Matrix.Translation(center) @ Matrix.Rotation(tilt, 4, "Y") @ Matrix.Diagonal((*size, 1))
        )
        verts = bmesh.ops.create_cube(self.bm, size=1, matrix=matrix)["verts"]
        if bevel:
            edges = list({e for v in verts for e in v.link_edges})
            made = bmesh.ops.bevel(
                self.bm, geom=edges, offset=bevel, segments=2, profile=0.5, affect="EDGES"
            )
            verts = [v for v in verts if v.is_valid] + made["verts"]
        self._finish(verts, material, False)

    def tube(self, start, end, radius, material, end_radius=None, sides=12):
        start, end = Vector(start), Vector(end)
        axis = end - start
        turn = axis.to_track_quat("Z", "Y").to_matrix().to_4x4()
        verts = bmesh.ops.create_cone(
            self.bm,
            cap_ends=True,
            segments=sides,
            radius1=radius,
            radius2=radius if end_radius is None else end_radius,
            depth=axis.length,
            matrix=Matrix.Translation((start + end) / 2) @ turn,
        )["verts"]
        self._finish(verts, material, True)

    def lathe(self, profile, material, center=(0, 0, 0), sides=20):
        """A turned shape such as a pot, from (radius, height) pairs."""
        rings = [
            [
                self.bm.verts.new(Vector(center) + Vector((r * math.cos(a), r * math.sin(a), z)))
                for a in (2 * math.pi * i / sides for i in range(sides))
            ]
            for r, z in profile
        ]
        for low, high in zip(rings, rings[1:], strict=False):
            for i in range(sides):
                j = (i + 1) % sides
                self.bm.faces.new((low[i], low[j], high[j], high[i]))
        self._finish([v for ring in rings for v in ring], material, True)

    def mesh(self) -> bpy.types.Mesh:
        mesh = bpy.data.meshes.new(self.name)
        self.bm.to_mesh(mesh)
        self.bm.free()
        for name in self.used:
            mesh.materials.append(self.library[name])
        return mesh


def house(materials, name, wall, width, height, shop, awning) -> bpy.types.Mesh:
    """A house whose front faces +X, with the front wall at x = 0."""
    m = Model(name, materials)
    depth = 2.6
    m.box((-depth / 2, 0, height / 2), (depth, width, height), wall, 0.04)
    m.box((-depth / 2 + 0.02, 0, 0.5), (depth + 0.04, width + 0.02, 1.0), "red", 0.03)
    m.box((-depth / 2 + 0.035, 0, 1.03), (depth + 0.07, width + 0.03, 0.07), "cream", 0.02)
    if shop:
        m.box((0.0, 0, 0.72), (0.12, width * 0.62, 1.3), "dark", 0.0)
        m.box((0.09, 0, 1.42), (0.16, width * 0.72, 0.13), "wood", 0.02)
        m.box((0.12, -width * 0.14, 0.33), (0.3, width * 0.36, 0.62), "cream", 0.03)
        for y in (-0.27, -0.14, -0.01):
            m.tube((0.12, y * width, 0.6), (0.12, y * width, 0.66), 0.1, "clay")
    else:
        m.box((0.0, 0, 0.66), (0.1, 0.62, 1.24), "wood", 0.0)
        for side in (-1, 1):
            m.box((0.05, side * 0.37, 0.68), (0.13, 0.12, 1.32), "stone", 0.02)
        m.box((0.05, 0, 1.38), (0.16, 0.92, 0.13), "stone", 0.02)
        m.box((0.16, 0, 0.05), (0.32, 0.9, 0.1), "stone", 0.02)
    if height > 2.4:
        for y in (-0.29, 0.29):
            m.box((0.0, y * width, height - 0.72), (0.07, 0.36, 0.5), "lamp", 0.0)
            m.box((0.05, y * width, height - 1.0), (0.14, 0.5, 0.07), "wood", 0.015)
            m.box((0.05, y * width, height - 0.45), (0.12, 0.5, 0.07), "wood", 0.015)
            m.box((0.05, y * width, height - 0.72), (0.05, 0.04, 0.5), "wood", 0.0)
    if awning:
        m.box((0.48, 0, 1.62), (0.95, width * 0.78, 0.035), awning, 0.01, tilt=0.32)
        for side in (-1, 1):
            y = side * width * 0.37
            m.tube((0.9, y, 0), (0.9, y, 1.47), 0.025, "wood", sides=8)
    # Roof: a slab that slopes toward the street, with rows of rounded tiles.
    slope = 0.36
    low, high = Vector((0.36, 0, height - 0.06)), Vector((-depth - 0.1, 0, 0))
    high.z = low.z + (low.x - high.x) * math.tan(slope)
    middle, length = (low + high) / 2, (high - low).length
    m.box(middle, (length, width + 0.16, 0.09), "roof", 0.015, tilt=slope)
    m.box((-depth, 0, height + 0.42), (0.12, width, 0.95), wall, 0.02)
    rows = round(width / 0.21)
    for i in range(rows):
        y = (i + 0.5) / rows * (width + 0.1) - (width + 0.1) / 2
        for k in range(7):
            a, b = low.lerp(high, k / 7), low.lerp(high, (k + 1.12) / 7)
            up = Vector((0, y, 0.055))
            m.tube(a + up, b + up, 0.072, "roof", end_radius=0.056, sides=10)
    return m.mesh()


def temple(materials) -> bpy.types.Mesh:
    """A small temple facing -Y."""
    m = Model("temple", materials)
    for i in range(4):
        m.box((0, 0.2 * i, 0.09 + 0.18 * i), (5.2 - 0.3 * i, 4.4 - 0.4 * i, 0.18), "stone", 0.02)
    m.box((0, 1.5, 2.0), (3.4, 1.8, 2.6), "red", 0.03)
    m.box((0, 0.58, 1.6), (0.9, 0.06, 1.8), "dark", 0.0)
    for i in range(6):
        x = -1.75 + 0.7 * i
        m.tube((x, -0.6, 0.72), (x, -0.6, 3.1), 0.17, "cream", end_radius=0.14, sides=18)
        m.box((x, -0.6, 3.16), (0.42, 0.42, 0.14), "cream", 0.02)
        m.box((x, -0.6, 0.76), (0.42, 0.42, 0.1), "cream", 0.02)
    m.box((0, 0.8, 3.38), (4.2, 3.4, 0.32), "cream", 0.03)
    for side in (-1, 1):
        m.box((side * 1.1, 0.8, 4.0), (2.5, 3.6, 0.13), "roof", 0.02, tilt=side * 0.42)
    front = [m.bm.verts.new(p) for p in ((-2.0, -0.8, 3.5), (2.0, -0.8, 3.5), (0, -0.8, 4.38))]
    m.bm.faces.new(front)
    m._finish(front, "cream", False)
    return m.mesh()


def amphora(materials) -> bpy.types.Mesh:
    m = Model("amphora", materials)
    outline = [(0.0, 0), (0.05, 0.01), (0.09, 0.12), (0.17, 0.34), (0.18, 0.46), (0.13, 0.58)]
    m.lathe([*outline, (0.055, 0.66), (0.055, 0.78), (0.08, 0.81), (0.05, 0.81), (0, 0.7)], "clay")
    for side in (-1, 1):
        m.tube((side * 0.05, 0, 0.76), (side * 0.14, 0, 0.7), 0.017, "clay", sides=8)
        m.tube((side * 0.14, 0, 0.7), (side * 0.135, 0, 0.55), 0.017, "clay", sides=8)
    return m.mesh()


def cypress(materials) -> bpy.types.Mesh:
    m = Model("cypress", materials)
    m.tube((0, 0, 0), (0, 0, 0.5), 0.07, "wood")
    outline = [(0.0, 0.3), (0.3, 0.5), (0.4, 1.0), (0.34, 1.9), (0.2, 2.8), (0.0, 3.5)]
    m.lathe(outline, "leaf", sides=14)
    return m.mesh()


def puff(materials, material: str, seed: int, detail: int = 4) -> bpy.types.Mesh:
    """A lumpy ball that looks like cotton. Many of them make the smoke."""
    m = Model(f"{material}_{seed}", materials)
    verts = bmesh.ops.create_icosphere(m.bm, subdivisions=detail, radius=1)["verts"]
    rng = random.Random(seed)  # noqa: S311 - decoration, not security
    lumps = [Vector([rng.gauss(0, 1) for _ in range(3)]).normalized() for _ in range(26)]
    for v in verts:
        direction = v.co.normalized()
        closest = max(direction.dot(lump) for lump in lumps)
        v.co = direction * (0.72 + 0.42 * max(0.0, (closest - 0.72) / 0.28) ** 0.6)
    m._finish(verts, material, True)
    return m.mesh()


def mountain(materials) -> bpy.types.Mesh:
    m = Model("mountain", materials)
    rng = random.Random(5)  # noqa: S311 - decoration, not security
    waves = [(rng.randint(3, 17), rng.uniform(0, 6.28), rng.uniform(0.2, 1)) for _ in range(14)]
    rings, sides = 40, 160
    grid = []
    for i in range(rings + 1):
        t = i / rings
        radius = 2.0 + 24 * t**1.25
        height = 14.5 * (1 - t) ** 1.55
        ring = []
        for j in range(sides):
            a = 2 * math.pi * j / sides
            ridge = sum(w * math.sin(n * a + p + 2.5 * t) for n, p, w in waves) / 14
            z = height * (1 + 0.35 * ridge * math.sin(math.pi * min(1, t * 1.4 + 0.08)))
            ring.append(m.bm.verts.new((radius * math.cos(a), radius * math.sin(a), z)))
        grid.append(ring)
    for low, high in zip(grid, grid[1:], strict=False):
        for j in range(sides):
            k = (j + 1) % sides
            m.bm.faces.new((low[j], high[j], high[k], low[k]))
    m._finish([v for ring in grid for v in ring], "mountain", True)
    return m.mesh()


# --- Scene ------------------------------------------------------------------------------------


def place(mesh, location, turn=0.0, scale=1.0, name=None) -> bpy.types.Object:
    """Adds an instance: objects that share a mesh use its memory only once."""
    item = bpy.data.objects.new(name or mesh.name, mesh)
    item.location, item.rotation_euler = location, (0, 0, turn)
    item.scale = (scale,) * 3 if isinstance(scale, int | float) else scale
    bpy.context.scene.collection.objects.link(item)
    return item


def animate(item, frames: int, at) -> None:
    """Straight-line movement between the first and last frame."""
    for frame, progress in ((1, 0.0), (frames, 1.0)):
        item.location, item.scale = at(progress)
        item.keyframe_insert("location", frame=frame)
        item.keyframe_insert("scale", frame=frame)


def build_street(materials) -> None:
    ground = Model("ground", materials)
    ground.box((0, 9, -0.25), (3.0, 34, 0.5), "paving", 0.0)
    for side in (-1, 1):
        ground.box((side * 3.4, 9, -0.12), (3.8, 34, 0.6), "stone", 0.04)
        for i in range(44):  # curb stones
            ground.box((side * 1.56, -7.6 + i * 0.77, 0.07), (0.24, 0.73, 0.3), "stone", 0.04)
    for y in (0.6, 9.4):  # stepping stones across the street
        for x in (-0.95, 0, 0.95):
            ground.box((x, y, 0.08), (0.62, 0.42, 0.28), "stone", 0.09)
    place(ground.mesh(), (0, 0, 0))

    kinds = [
        house(materials, "shop_ochre", "ochre", 2.7, 2.75, True, "cloth"),
        house(materials, "house_cream", "cream", 2.3, 3.3, False, None),
        house(materials, "shop_rose", "rose", 2.5, 2.3, True, "cloth2"),
        house(materials, "house_ochre", "ochre", 2.1, 2.9, False, None),
        house(materials, "shop_cream", "cream", 2.8, 3.0, True, "cloth"),
    ]
    widths = [2.7, 2.3, 2.5, 2.1, 2.8]
    for side, order in ((-1, [1, 0, 3, 4, 2, 1, 0, 3]), (1, [4, 3, 2, 1, 0, 2, 4, 1])):
        y = -6.6
        for kind in order:
            y += widths[kind] / 2
            place(kinds[kind], (side * 2.45, y, 0.17), 0 if side < 0 else math.pi)
            y += widths[kind] / 2 + 0.1

    rng = random.Random(8)  # noqa: S311 - decoration, not security
    pot, tree = amphora(materials), cypress(materials)
    for side in (-1, 1):
        for y in (-3.1, -0.4, 2.3, 5.2, 7.7, 10.6):
            for _ in range(rng.randint(2, 4)):
                spot = (side * rng.uniform(1.85, 2.2), y + rng.uniform(-0.4, 0.4), 0.17)
                place(pot, spot, rng.uniform(0, 6), rng.uniform(0.75, 1.1))
    for x, y, size in ((-4.4, 14, 1.2), (4.3, 13.5, 1.3), (-3.2, 16.5, 1.0), (3.4, 16.2, 1.1)):
        place(tree, (x, y, 0.1), 0, size)
    place(temple(materials), (0, 16.6, 0), 0, 0.95)


def build_eruption(materials, frames: int) -> None:
    peak = Vector((1.5, 62, 14.0))
    place(mountain(materials), (peak.x, peak.y, -0.6))
    rng = random.Random(21)  # noqa: S311 - decoration, not security
    balls = [puff(materials, "smoke", seed) for seed in range(4)]
    glow = puff(materials, "fire", 9)
    place(glow, peak + Vector((0, 0, -0.6)), 0, (1.9, 1.9, 1.1))
    # A tall column that spreads at the top, like an umbrella pine.
    for i in range(260):
        t = (i + rng.random()) / 260
        crown = max(0.0, (t - 0.58) / 0.42)
        spread = 0.7 + 1.5 * t + 11 * crown**0.8
        angle, reach = rng.uniform(0, 2 * math.pi), rng.uniform(0.35, 1) * spread
        base = Vector((math.cos(angle) * reach, math.sin(angle) * reach * 0.6, 17 * t**0.85))
        size = 0.85 + 1.0 * t + 0.9 * crown
        ball = place(rng.choice(balls), peak, rng.uniform(0, 6))

        def at(p, base=base, size=size, crown=crown):
            outward = Vector((base.x, base.y, 0)) * 0.05 * crown
            rise = Vector((0, 0, 0.9 * (1 - 0.75 * crown)))
            return peak + base + (rise + outward) * p, (size * (1 + 0.07 * p),) * 3

        animate(ball, frames, at)
    flake = puff(materials, "ash", 3, detail=1)
    for _ in range(260):
        start = Vector((rng.uniform(-3, 3), rng.uniform(-5, 16), rng.uniform(0.5, 7)))
        drift = Vector((rng.uniform(-0.3, 0.1), 0, rng.uniform(-1.0, -0.6)))
        size = rng.uniform(0.008, 0.022)
        item = place(flake, start, rng.uniform(0, 6))
        animate(item, frames, lambda p, s=start, d=drift, z=size: (s + d * p, (z,) * 3))


def build_light() -> None:
    world = bpy.data.worlds.new("sky")
    bpy.context.scene.world = world
    nodes, links = world.node_tree.nodes, world.node_tree.links
    place_, split, ramp = (
        nodes.new(kind)
        for kind in ("ShaderNodeTexCoord", "ShaderNodeSeparateXYZ", "ShaderNodeValToRGB")
    )
    links.new(place_.outputs["Generated"], split.inputs["Vector"])
    links.new(split.outputs["Z"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], nodes["Background"].inputs["Color"])
    colors = ramp.color_ramp
    colors.elements[0].position, colors.elements[0].color = 0.0, (0.95, 0.36, 0.12, 1)
    colors.elements[1].position, colors.elements[1].color = 0.62, (0.06, 0.09, 0.16, 1)
    colors.elements.new(0.16).color = (0.62, 0.26, 0.17, 1)
    colors.elements.new(0.34).color = (0.20, 0.17, 0.22, 1)
    nodes["Background"].inputs["Strength"].default_value = 0.75

    def lamp(kind, location, target, color, energy, **settings):
        data = bpy.data.lights.new("light", kind)
        data.color, data.energy = color, energy
        for key, value in settings.items():
            setattr(data, key, value)
        item = bpy.data.objects.new("light", data)
        item.location = location
        item.rotation_euler = (
            (Vector(target) - Vector(location)).to_track_quat("-Z", "Y").to_euler()
        )
        bpy.context.scene.collection.objects.link(item)

    lamp("SUN", (-5, -14, 15), (0, 2, 0), (1.0, 0.74, 0.5), 3.6, angle=0.03)
    lamp("POINT", (1.5, 58, 17), (0, 0, 0), (1.0, 0.25, 0.05), 16000, shadow_soft_size=2)


def build_camera(frames: int) -> None:
    scene = bpy.context.scene
    data = bpy.data.cameras.new("camera")
    data.lens = 36
    data.clip_end = 200
    data.dof.use_dof = True
    data.dof.focus_distance = 11
    data.dof.aperture_fstop = 1.0  # a very open lens makes the street look like a miniature
    camera = bpy.data.objects.new("camera", data)
    scene.collection.objects.link(camera)
    scene.camera = camera
    for frame, spot in ((1, (0.5, -8.6, 3.7)), (frames, (0.3, -7.7, 3.5))):
        camera.location = spot
        direction = Vector((0.15, 8, 4.0)) - camera.location
        camera.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
        camera.keyframe_insert("location", frame=frame)
        camera.keyframe_insert("rotation_euler", frame=frame)


# --- Render -----------------------------------------------------------------------------------


def use_cycles_gpu() -> str:
    """Chooses the graphics card for Cycles. Returns the method used, or CPU."""
    import addon_utils

    addon_utils.enable("cycles", default_set=True)
    preferences = bpy.context.preferences.addons["cycles"].preferences
    for method in ("OPTIX", "CUDA"):
        try:
            preferences.compute_device_type = method
            preferences.refresh_devices()
        except (TypeError, RuntimeError, AttributeError):
            continue
        cards = [d for d in preferences.devices if d.type == method]
        if cards:
            for device in preferences.devices:
                device.use = device.type == method
            return method
    return "CPU"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", choices=("eevee", "cycles"), required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--frames", type=int, required=True, help="length of the shot")
    parser.add_argument("--render", type=int, nargs="+", help="only these frames")
    parser.add_argument("--percent", type=int, default=100)
    options = parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])
    events = (options.out / f"{options.engine}_events.jsonl").open("w", encoding="utf-8")

    def log(event: str, **details) -> None:
        # Written at once, so the report still works if Blender crashes.
        events.write(json.dumps({"event": event, "time": time.time(), **details}) + "\n")
        events.flush()

    log("started", blender=bpy.app.version_string)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.preferences.edit.keyframe_new_interpolation_type = "LINEAR"
    materials = make_materials(options.out / "textures")
    build_street(materials)
    build_eruption(materials, options.frames)
    build_light()
    build_camera(options.frames)

    scene = bpy.context.scene
    render = scene.render
    render.resolution_x, render.resolution_y = 1080, 1920
    render.resolution_percentage = options.percent
    render.fps = FPS
    render.use_persistent_data = True
    render.image_settings.file_format = "PNG"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.frame_start, scene.frame_end = 1, options.frames
    device = "graphics card"
    if options.engine == "cycles":
        device = use_cycles_gpu()
        render.engine = "CYCLES"
        scene.cycles.device = "CPU" if device == "CPU" else "GPU"
        scene.cycles.samples = SAMPLES["cycles"]
        scene.cycles.use_denoising = True
    else:
        render.engine = "BLENDER_EEVEE"
        scene.eevee.taa_render_samples = SAMPLES["eevee"]
        scene.eevee.use_raytracing = True
    render.filepath = str(options.out / options.engine / "frame_####")
    if options.engine == "eevee":
        bpy.ops.wm.save_as_mainfile(filepath=str(options.out / "street.blend"), compress=True)

    bpy.app.handlers.render_pre.append(lambda *_: log("frame_started", frame=scene.frame_current))
    bpy.app.handlers.render_write.append(lambda *_: log("frame_saved", frame=scene.frame_current))
    log("ready", device=device, samples=SAMPLES[options.engine], percent=options.percent)
    for frame in options.render or []:
        scene.frame_set(frame)
        render.filepath = str(options.out / options.engine / f"frame_{frame:04}")
        bpy.ops.render.render(write_still=True)
    if not options.render:
        bpy.ops.render.render(animation=True)
    if options.engine == "eevee":
        try:
            import gpu

            log(
                "graphics",
                renderer=gpu.platform.renderer_get(),
                driver=gpu.platform.version_get(),
                method=gpu.platform.backend_type_get(),
            )
        except Exception as error:  # the card's name is useful, not essential
            log("graphics", error=str(error))
    log("finished")
    events.close()


if __name__ == "__main__":
    main()
