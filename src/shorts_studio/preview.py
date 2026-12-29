"""The preview: the whole video, small and quick. The owner approves it before the full render."""

from pathlib import Path
from typing import Any

from shorts_studio.concepts import Concept
from shorts_studio.modules import Paused
from shorts_studio.render import PREVIEW_PERCENT, render_shots
from shorts_studio.scene_work import SceneWork, reject, work_on_scenes
from shorts_studio.video import make_video, write_texts
from shorts_studio.worker import Job


def make_preview(job: Job, concept: Concept) -> Any:
    plan, voice = job.results["shot_list"], job.results.get("voice")
    frames, result = _render(job, concept)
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


def _render(job: Job, concept: Concept) -> tuple[list[Path], dict[str, Any]]:
    """Renders with Claude's 3D work, or with the app's own scenes if that does not work."""
    scene = work_on_scenes(job, concept)
    if scene and scene.code:
        try:
            frames, result = render_shots(job, concept, PREVIEW_PERCENT, scene.code)
            return frames, result | {"scene": scene.saved()}
        except Paused:
            raise
        except Exception as error:
            reject(job, error)
            scene = SceneWork(None, "", str(error) or type(error).__name__)
    frames, result = render_shots(job, concept, PREVIEW_PERCENT)
    return frames, result | {"scene": scene.saved() if scene else None}
