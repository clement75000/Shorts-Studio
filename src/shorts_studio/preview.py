"""The preview: the whole video, small and quick. The owner approves it before the full render."""

import time
from pathlib import Path
from typing import Any

from shorts_studio.concepts import Concept
from shorts_studio.modules import Shot
from shorts_studio.video import make_video, write_texts
from shorts_studio.worker import Job

PERCENT = 40  # of the full width and height


def make_preview(job: Job, concept: Concept) -> Any:
    plan, voice = job.results["shot_list"], job.results.get("voice")
    started = time.monotonic()
    frames: list[Path] = []
    mistakes: list[str] = []
    check = getattr(job.modules.engine, "mistakes", None)
    scene = {"plan": plan, "kit": str(concept.folder / "kit"), "style": concept.style}
    for shot in plan["shots"]:
        wanted = Shot(shot["name"], shot["seconds"], scene)
        frames += job.modules.engine.render(wanted, job.folder / shot["name"], PERCENT)
        if check:
            mistakes += [f"{shot['name']}: {found}" for found in check(wanted, PERCENT)]
    minutes = (time.monotonic() - started) / 60

    texts = None
    if voice:
        script = job.results["script"]
        texts = job.folder / "texts.ass"
        write_texts(
            texts,
            voice["words"],
            voice["lines"],
            plan["seconds"],
            note=script.get("source_note", ""),
            extras={line["id"]: line["on_screen"] for line in script["lines"]},
            countdown=concept.countdown,
        )
    video = job.folder / "preview.mp4"
    make_video(frames, Path(voice["audio"]) if voice else None, texts, video)
    return {
        "video": str(video),
        "seconds": plan["seconds"],
        "frames": len(frames),
        "mistakes": mistakes,
        "minutes": round(minutes, 1),
        "vram_peak": getattr(job.modules.engine, "vram_peak", None),
    }
