"""The storyboard: one quick picture of every shot, before the long 3D work.

The pictures come from the app's own simple scenes. They show the places, the light and what the
camera sees, not the finished look. Each one is kept, so after a change only the shots that
changed are made again.
"""

import json
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from shorts_studio.blender_engine import is_whole
from shorts_studio.concepts import Concept
from shorts_studio.modules import Shot
from shorts_studio.processes import awake
from shorts_studio.render import PREVIEW_PERCENT, PROGRESS, shots_of
from shorts_studio.worker import Job

FILE = "pictures.json"


def draw_storyboard(job: Job, concept: Concept) -> Any:
    started = time.monotonic()
    folder = job.folder.parents[3] / "storyboards" / str(job.project.id)
    shots = shots_of(job, concept)
    ready = {shot.name: path for shot in shots if (path := _kept(job, shot, folder))}
    note_pictures(job.folder, ready)
    with awake():
        for number, shot in enumerate(shots, 1):
            if shot.name in ready:
                continue
            text = f"Drawing shot {number} of {len(shots)}"
            (job.folder / PROGRESS).write_text(json.dumps({"text": text}), encoding="utf-8")
            [ready[shot.name]] = job.modules.engine.stills(
                shot, folder / shot.name, [_middle(shot)], PREVIEW_PERCENT
            )
            note_pictures(job.folder, ready)  # the page shows each picture at once
    return {"pictures": len(ready), "minutes": round((time.monotonic() - started) / 60, 1)}


def note_pictures(folder: Path, pictures: Mapping[str, Path]) -> None:
    new = folder / f"{FILE}.new"
    text = json.dumps({name: str(path.resolve()) for name, path in pictures.items()})
    new.write_text(text, encoding="utf-8")
    for _ in range(10):
        try:
            new.replace(folder / FILE)
            return
        except PermissionError:
            time.sleep(0.05)  # Windows refuses while the page reads the file
    new.replace(folder / FILE)


def pictures_of(folder: Path) -> dict[str, Path]:
    """The pictures of one attempt that are ready, by shot."""
    try:
        found = json.loads((folder / FILE).read_text(encoding="utf-8"))
    except OSError, ValueError:
        return {}
    return {name: Path(path) for name, path in found.items() if Path(path).is_file()}


def _middle(shot: Shot) -> int:
    return (shot.frames + 1) // 2


def _kept(job: Job, shot: Shot, folder: Path) -> Path | None:
    """The picture of this exact shot, if an earlier attempt made it."""
    scene = job.modules.engine.frames_folder(shot, PREVIEW_PERCENT).name
    path = folder / shot.name / scene / f"frame_{_middle(shot):04}.png"
    return path if path.is_file() and is_whole(path) else None
