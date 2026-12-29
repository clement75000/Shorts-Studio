"""Cloth that hangs around a body, worked out again for each picture. Runs inside Blender.

It is not a simulation. For each height, the cloth follows the outline of the body; below the
hips it hangs from what is above it, and on the floor it spreads. Folds stay at the same place of
the cloth, so they do not swim over it.
"""

import math

import bpy
import numpy as np
from mathutils import Vector, noise


def noise_map(rows: int, columns: int, high: float, around: float, seed: float) -> np.ndarray:
    """Soft irregularities between -1 and 1, without a seam around the body."""
    made = np.empty((rows, columns), np.float32)
    for i in range(rows):
        for k in range(columns):
            a = 2 * math.pi * k / columns
            spot = Vector((around * math.cos(a), around * math.sin(a) + seed, high * i / rows))
            made[i, k] = noise.noise(spot)
    return made


def ridges(phase: np.ndarray) -> np.ndarray:
    """Round folds with sharp valleys, from 0 to 1."""
    return np.abs(np.sin(phase)) ** 0.6


class Toga:
    """The toga: from the left shoulder to the right hip, and down to the ankles."""

    ROWS, COLUMNS, SIDES = 250, 540, 120

    def __init__(self, parent, body, material, border):
        self.body = body  # gives the points of the body under the cloth, for the current pose
        rows, columns = self.ROWS, self.COLUMNS
        self.angles = np.linspace(0, 2 * math.pi, columns, endpoint=False)
        left = 0.5 + 0.5 * np.cos(self.angles)
        self.shoulder = left * left * (3 - 2 * left)  # 1 over the left shoulder, 0 at the hip
        self.part = np.linspace(0, 1, rows)[:, None]  # 0 at the upper edge, 1 at the hem
        self.folds = self._folds()
        faces = np.empty((rows - 1, columns, 4), np.int32)
        index = np.arange(rows * columns).reshape(rows, columns)
        faces[..., 0], faces[..., 1] = index[:-1], np.roll(index, -1, 1)[:-1]
        faces[..., 2], faces[..., 3] = np.roll(index, -1, 1)[1:], index[1:]
        mesh = bpy.data.meshes.new("toga")
        mesh.from_pydata(np.zeros((rows * columns, 3)), [], faces.reshape(-1, 4).tolist())
        mesh.materials.append(material)
        mesh.materials.append(border)
        border_rows = np.zeros((rows - 1, columns), np.int32)
        border_rows[-9:-3] = 1
        mesh.polygons.foreach_set("material_index", border_rows.ravel())
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
        self.thing = bpy.data.objects.new("toga", mesh)
        self.thing.parent = parent
        bpy.context.scene.collection.objects.link(self.thing)
        thick = self.thing.modifiers.new("thickness", "SOLIDIFY")
        thick.thickness, thick.offset = 0.004, 1

    def _folds(self) -> np.ndarray:
        rows, columns = self.ROWS, self.COLUMNS
        length = 0.90 + 0.45 * self.shoulder[None, :]  # about how long the cloth is
        down = self.part * length
        a = self.angles[None, :]
        warp = 1.7 * noise_map(rows, columns, 2.2, 1.1, 7)
        big = noise_map(rows, columns, 2.6, 1.6, 31)
        fine = noise_map(rows, columns, 9.0, 5.0, 57)
        edge = np.exp(-((down / 0.17) ** 4))  # thick rolls along the upper edge
        rolls = 0.021 * ridges(down * math.pi / 0.040 + 0.9 * warp)
        near = np.exp(-down / 0.34)
        across = 0.017 * ridges(down / 0.034 + 1.9 * warp + 0.6 * np.sin(2 * a))
        hang = 0.024 * ridges(a * 9 + 1.5 * warp - 1.3 * down)
        small = 0.007 * ridges(a * 21 + 3.2 * warp + 1.7 * fine)
        loose = np.minimum(1, 0.45 + 0.75 * down)
        folds = near * across + (1 - near) * (hang + small) * loose
        folds = folds * (1 - 0.7 * edge) + rolls * edge
        folds += 0.014 * big + 0.003 * fine + 0.010
        return folds * np.minimum(1, 0.35 + down / 0.03)

    def update(self) -> None:
        points, waist, shoulder = self.body()
        waist_z, shoulder_z = waist.z + 0.07, shoulder.z + 0.055
        heights = np.linspace(shoulder_z + 0.03, 0.0, 80)
        sides = np.linspace(0, 2 * math.pi, self.SIDES, endpoint=False)
        ways = np.stack([np.cos(sides), np.sin(sides)], 1)
        reach = np.full((len(heights), self.SIDES), -np.inf)
        for i, z in enumerate(heights):
            close = points[np.abs(points[:, 2] - z) < 0.04][:, :2]
            if len(close) > 2:
                reach[i] = (close @ ways.T).max(0)
            if i and z < waist_z + 0.12:
                reach[i] = np.maximum(reach[i], reach[i - 1] - 0.0015)
            if i and not np.isfinite(reach[i]).all():
                reach[i] = reach[i - 1]
        reach[~np.isfinite(reach)] = 0.05
        opposite = np.roll(reach, self.SIDES // 2, 1)
        quarter = self.SIDES // 4
        half = (reach - opposite) / 2
        middle = np.stack([half[:, 0], half[:, quarter]], 1)
        middle = _soften(middle, 6)
        own = reach - middle @ ways.T
        cosines = np.cos(sides[:, None] - sides[None, :])
        far = np.where(cosines > 0.05, 1 / np.maximum(cosines, 0.05), np.inf)
        radius = (own[:, None, :] * far[None]).min(2)
        radius = _soften(radius, 5)
        for _ in range(3):
            radius = (radius + np.roll(radius, 1, 1) + np.roll(radius, -1, 1)) / 3

        top = waist_z + (shoulder_z - waist_z) * self.shoulder[None, :]
        top = top - 0.03 * np.maximum(0, -np.sin(self.angles))[None, :] * (1 - self.shoulder)
        z = top + (0.115 - top) * self.part
        under = np.maximum(0, 0.012 - z)
        row = np.clip((heights[0] - z) / (heights[0] - heights[-1]), 0, 1) * (len(heights) - 1)
        low = np.minimum(row.astype(int), len(heights) - 2)
        rest = row - low
        column = self.angles / (2 * math.pi) * self.SIDES
        first = column.astype(int) % self.SIDES
        aside = (column - column.astype(int))[None, :]
        second = (first + 1) % self.SIDES

        def read(table, line):
            return table[line, first] * (1 - aside) + table[line, second] * aside

        r = read(radius, low) * (1 - rest) + read(radius, low + 1) * rest
        r = r + self.folds + 0.55 * under
        center = middle[low] * (1 - rest)[..., None] + middle[low + 1] * rest[..., None]
        made = np.empty((self.ROWS, self.COLUMNS, 3), np.float32)
        made[..., 0] = center[..., 0] + r * np.cos(self.angles)
        made[..., 1] = center[..., 1] + r * np.sin(self.angles)
        made[..., 2] = np.maximum(z, 0.012 + 0.25 * self.folds)
        # The upper edge turns inward, so that nobody sees that the cloth is hollow.
        for number, (inward, lower) in enumerate(((0.035, 0.022), (0.016, 0.006))):
            made[number, :, 0] -= inward * np.cos(self.angles)
            made[number, :, 1] -= inward * np.sin(self.angles)
            made[number, :, 2] -= lower
        self.thing.data.vertices.foreach_set("co", made.ravel())
        self.thing.data.update()


def _soften(table: np.ndarray, times: int) -> np.ndarray:
    for _ in range(times):
        inner = (table[:-2] + table[1:-1] + table[2:]) / 3
        table = np.concatenate([table[:1], inner, table[-1:]])
    return table
