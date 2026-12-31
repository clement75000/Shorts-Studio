"""The preview: the whole video, small and quick. The owner approves it before the full render."""

import shutil
from pathlib import Path
from typing import Any

from shorts_studio.concepts import Concept
from shorts_studio.modules import Paused
from shorts_studio.render import PREVIEW_PERCENT, render_shots
from shorts_studio.scene_work import CODE, SceneWork, reject, work_on_scenes
from shorts_studio.soundtrack import audio_of
from shorts_studio.texts import fit, over_video
from shorts_studio.video import make_video
from shorts_studio.worker import Job


def make_preview(job: Job, concept: Concept) -> Any:
    frames, result = _render(job, concept)
    video = job.folder / "preview.mp4"
    texts = fit(job, concept, {shot["name"]: Path(shot["folder"]) for shot in result["shots"]})
    over = over_video(job, concept, PREVIEW_PERCENT, texts)
    make_video(frames, audio_of(job), over, video)
    made = {"video": str(video), "seconds": job.results["shot_list"]["seconds"], "texts": texts}
    problems = [_texts_problem(job), (texts or {}).get("problem")]
    made["texts_problem"] = " ".join(problem for problem in problems if problem) or None
    return made | {"made_from": _made_from(job)} | result


def _render(job: Job, concept: Concept) -> tuple[list[Path], dict[str, Any]]:
    """Renders with Claude's 3D work. A concept without it gets the scenes of its own kit."""
    for last in (False, True):
        same = None if last else _same_scenes(job)  # what failed is repaired
        scene = same or work_on_scenes(job, concept)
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


def _texts_problem(job: Job) -> str | None:
    texts = job.results.get("texts") or {}
    if texts.get("problem") and not texts.get("design"):
        return f"These are the app's own texts. {texts['problem']}"
    return texts.get("problem")


def _made_from(job: Job) -> dict[str, Any]:
    """The attempts that decide the 3D scenes."""
    used = job.input.get("uses_attempts", {})
    return {name: used[name] for name in ("shot_list", "storyboard") if name in used}


def _same_scenes(job: Job) -> SceneWork | None:
    """The 3D work of the last preview, if only something else changed, such as the texts.

    A note about the captions must never start hours of 3D work.
    """
    last = job.history[-1] if job.history else {}
    if job.feedback or not last.get("scene") or last.get("made_from") != _made_from(job):
        return None
    if not Path(last["scene"]["code"]).is_file():
        return None
    code = job.folder / CODE
    shutil.copyfile(last["scene"]["code"], code)
    return SceneWork(str(code.resolve()), last["scene"]["summary"], last["scene"]["review"])
