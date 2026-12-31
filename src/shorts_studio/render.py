"""The full render: every picture of the approved video, at its full size.

It can take hours. Each picture is saved as soon as it is made, so the render goes on where it
stopped, whatever interrupted it.
"""

import json
import shutil
import struct
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from shorts_studio.concepts import Concept
from shorts_studio.kit import Kit
from shorts_studio.modules import Shot
from shorts_studio.video import HEIGHT, WIDTH
from shorts_studio.worker import Job

PREVIEW_PERCENT = 40  # of the full width and height
PROGRESS = "progress.json"
BYTES_PER_PICTURE = 5_000_000  # a little more than a full picture takes
BYTES_LEFT_FREE = 5_000_000_000


class RenderError(Exception):
    """The full render cannot be made. The message says why."""


def render_video(job: Job, concept: Concept) -> Any:
    engine = job.modules.engine
    if job.results.get("voice", {}).get("is_draft"):
        raise RenderError(
            "This video has a draft voice, which may not be published. Choose an official"
            " one with: shorts-studio voice use ttsforfree, or: shorts-studio voice use azure. Then"
            " run the Voice step again"
        )
    shots = shots_of(job, concept)
    is_ready = getattr(engine, "is_ready", None)
    if is_ready and not all(is_ready(shot, PREVIEW_PERCENT) for shot in shots):
        raise RenderError(
            "The 3D parts or the settings changed after you approved the preview, so the full"
            " video would look different. Run the Preview step again and look at it"
        )
    pictures = sum(shot.frames for shot in shots)
    made = sum(count_pictures(folder) for folder in _folders(job, shots, 100))
    needed = (pictures - made) * BYTES_PER_PICTURE + BYTES_LEFT_FREE
    free = shutil.disk_usage(job.folder).free
    if made < pictures and free < needed:
        raise RenderError(
            f"The disk has {free / 1e9:.0f} GB free, and the pictures need about"
            f" {needed / 1e9:.0f} GB. Free some space, then run this step again"
        )
    frames, result = render_shots(job, concept, 100)
    for frame in frames:
        if _size(frame) != (WIDTH, HEIGHT):
            raise RenderError(f"{frame} is not {WIDTH} x {HEIGHT} pixels")
    return result


def render_shots(
    job: Job, concept: Concept, percent: int, code: str | Path | None = None
) -> tuple[list[Path], dict[str, Any]]:
    """Renders every shot, and returns the pictures with what the owner should know."""
    engine, shots = job.modules.engine, shots_of(job, concept, code)
    started = time.monotonic()
    folders = _folders(job, shots, percent)
    progress = {
        "shots": [[str(folder), shot.frames] for folder, shot in zip(folders, shots, strict=True)],
        "already": sum(count_pictures(folder) for folder in folders),
        "started": time.time(),
    }
    (job.folder / PROGRESS).write_text(json.dumps(progress), encoding="utf-8")
    check = getattr(engine, "mistakes", None)
    frames: list[Path] = []
    made, mistakes = [], []
    for shot in shots:
        pictures = engine.render(shot, job.folder / shot.name, percent)
        frames += pictures
        made.append({"name": shot.name, "folder": str(pictures[0].parent), "frames": len(pictures)})
        if check:
            mistakes += [f"{shot.name}: {found}" for found in check(shot, percent)]
    return frames, {
        "shots": made,
        "frames": len(frames),
        "mistakes": mistakes,
        "minutes": round((time.monotonic() - started) / 60, 1),
        "vram_peak": getattr(engine, "vram_peak", None),
    }


def shots_of(job: Job, concept: Concept, code: str | Path | None = None) -> list[Shot]:
    """The shots, with Claude's 3D code: the one given, or the one of the approved preview."""
    plan = job.results["shot_list"]
    if not fits(plan, concept.kit):
        raise RenderError(
            "The 3D kit changed after these shots were planned. Run the Shot list step again: your"
            " script and voice are kept"
        )
    code = code or (job.results.get("preview", {}).get("scene") or {}).get("code")
    scene = {"plan": plan, "kit": str(concept.kit.folder), "style": concept.style}
    scene["code"] = str(code) if code else None
    if concept.saved_style:
        scene["saved_style"] = str(concept.saved_style.folder)
    return [Shot(shot["name"], shot["seconds"], scene) for shot in plan["shots"]]


def fits(plan: Mapping[str, Any], kit: Kit) -> bool:
    """Whether the kit still has every part of a shot list, which may be older than the kit."""
    models = {member["id"]: kit.models.get(member["model"]) for member in plan["cast"]}
    return all(models.values()) and all(
        shot["light"] in kit.lights
        and shot["place"] in kit.places
        and all(
            member["spot"] in kit.places[shot["place"]].spots
            and member["action"] in models[member["id"]].actions
            for member in shot["cast"]
        )
        for shot in plan["shots"]
    )


def count_pictures(folder: Path) -> int:
    return sum(1 for _ in folder.glob("frame_*.png"))


def describe_progress(folder: Path, now: float | None = None) -> str:
    """How far a render has come, from the pictures that are on the disk."""
    try:
        saved = json.loads((folder / PROGRESS).read_text(encoding="utf-8"))
    except OSError, ValueError:
        return "Getting ready"
    if "text" in saved:
        return saved["text"]
    counts = [(count_pictures(Path(place)), wanted) for place, wanted in saved["shots"]]
    done, total = sum(count for count, _ in counts), sum(wanted for _, wanted in counts)
    if done >= total:
        return "All pictures are made. Finishing"
    shot = next(number for number, (count, wanted) in enumerate(counts, 1) if count < wanted)
    text = f"Shot {shot} of {len(counts)}: {done} of {total} pictures"
    new = done - saved["already"]
    if new < 10:  # too early to know
        return text
    each = ((now or time.time()) - saved["started"]) / new
    return f"{text}, about {_duration((total - done) * each)} left"


def _duration(seconds: float) -> str:
    hours, minutes = divmod(max(1, round(seconds / 60)), 60)
    parts = [f"{hours} hour{'s' * (hours > 1)}"] if hours else []
    if minutes:
        parts.append(f"{minutes} minute{'s' * (minutes > 1)}")
    return " ".join(parts)


def _folders(job: Job, shots: list[Shot], percent: int) -> list[Path]:
    where = getattr(job.modules.engine, "frames_folder", None)
    return [where(shot, percent) if where else job.folder / shot.name for shot in shots]


def _size(picture: Path) -> tuple[int, int]:
    with picture.open("rb") as file:
        start = file.read(24)
    return struct.unpack(">II", start[16:24]) if len(start) == 24 else (0, 0)
