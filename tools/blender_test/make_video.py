"""Turns the rendered frames into an MP4. Runs inside Blender, which has a video encoder."""

import sys
from pathlib import Path

import bpy


def main() -> None:
    folder, video = (Path(a) for a in sys.argv[sys.argv.index("--") + 1 :])
    frames = sorted(folder.glob("frame_*.png"))
    scene = bpy.context.scene
    strips = scene.sequence_editor_create().strips
    strip = strips.new_image("frames", str(frames[0]), channel=1, frame_start=1)
    for frame in frames[1:]:
        strip.elements.append(frame.name)
    size = strip.elements[0]
    scene.frame_start, scene.frame_end = 1, len(frames)
    strip.frame_final_duration = len(frames)
    render = scene.render
    render.resolution_x, render.resolution_y = size.orig_width, size.orig_height
    render.resolution_percentage = 100
    render.fps = 24
    scene.view_settings.view_transform = "Standard"  # the frames already have their final colors
    render.image_settings.media_type = "VIDEO"
    render.image_settings.file_format = "FFMPEG"
    render.ffmpeg.format = "MPEG4"
    render.ffmpeg.codec = "H264"
    render.ffmpeg.constant_rate_factor = "HIGH"
    render.filepath = str(video)
    bpy.ops.render.render(animation=True)


if __name__ == "__main__":
    main()
