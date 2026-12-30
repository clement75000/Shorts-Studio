"""The preview: the whole video, small and quick. The owner approves it before the full render."""

from pathlib import Path
from typing import Any

from shorts_studio.concepts import Concept
from shorts_studio.edit import write_video_texts
from shorts_studio.modules import Paused
from shorts_studio.render import PREVIEW_PERCENT, render_shots
from shorts_studio.scene_work import reject, work_on_scenes
from shorts_studio.video import make_video
from shorts_studio.worker import Job


def make_preview(job: Job, concept: Concept) -> Any:
    voice = job.results.get("voice")
    frames, result = _render(job, concept)
    audio = Path(voice["audio"]) if voice else None
    video = job.folder / "preview.mp4"
    make_video(frames, audio, write_video_texts(job, concept), video)
    return {"video": str(video), "seconds": job.results["shot_list"]["seconds"]} | result


def _render(job: Job, concept: Concept) -> tuple[list[Path], dict[str, Any]]:
    """Renders with Claude's 3D work. A concept without it gets the scenes of its own kit."""
    for last in (False, True):
        scene = work_on_scenes(job, concept)
        if scene is None:
            frames, result = render_shots(job, concept, PREVIEW_PERCENT)
            return frames, result | {"scene": None}
        try:
            frames, result = render_shots(job, concept, PREVIEW_PERCENT, scene.code)
        except Paused:
            raise
        except Exception as error:
            reject(job, error)  # Claude repairs it at once, and at the next try
            if last:
                raise
            continue
        # The store keeps these lessons if the owner approves this preview.
        lessons = (scene.review or {}).get("lessons", [])
        return frames, result | {"scene": scene.saved(), "lessons": lessons}
    raise AssertionError("not reached")
