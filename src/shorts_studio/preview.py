"""The preview: the whole video, small and quick. The owner approves it before the full render."""

from pathlib import Path
from typing import Any

from shorts_studio.concepts import Concept
from shorts_studio.render import PREVIEW_PERCENT, render_shots
from shorts_studio.video import make_video, write_texts
from shorts_studio.worker import Job


def make_preview(job: Job, concept: Concept) -> Any:
    plan, voice = job.results["shot_list"], job.results.get("voice")
    frames, result = render_shots(job, concept, PREVIEW_PERCENT)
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
    return {"video": str(video), "seconds": plan["seconds"]} | result
