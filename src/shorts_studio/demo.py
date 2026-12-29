"""Sends a pretend video through every step, with the fake tools.

It shows that the pipeline works before the real steps exist. Nothing here is real content, and
nothing is kept: the files go in a temporary folder.
"""

import json
import tempfile
from collections.abc import Callable
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from typing import Any

from shorts_studio.database import open_database
from shorts_studio.fakes import FakeYouTube, fake_modules
from shorts_studio.modules import Shot
from shorts_studio.steps import STEP_BY_NAME, STEPS, Approval
from shorts_studio.store import NotAllowed, Store
from shorts_studio.worker import Job, StepFunction, Worker

ANSWERS = (
    {"topics": ["Demo topic"]},
    {"ideas": [{"title": "Demo idea", "score": 7}]},
    {"claims": []},
    {"lines": [{"text": "This is a demo", "not_a_fact": True}]},
    {"title": "Demo video", "description": "The narration uses a synthetic voice."},
)


def _ask_claude(job: Job) -> Any:
    return job.modules.claude.ask(f"Do the step {job.step}", {"type": "object"})


def _voice(job: Job) -> Any:
    text = " ".join(line["text"] for line in job.results["script"]["lines"])
    speech = job.modules.voice.speak(text, job.folder / "voice.wav")
    return asdict(speech) | {"audio": str(speech.audio)}


def _shot_list(job: Job) -> Any:
    return {"shots": [{"name": "street", "seconds": job.results["voice"]["seconds"]}]}


def _render(percent: int) -> StepFunction:
    def render(job: Job) -> Any:
        frames = []
        for shot in job.results["shot_list"]["shots"]:
            wanted = Shot(shot["name"], shot["seconds"], scene={})
            frames += job.modules.engine.render(wanted, job.folder / shot["name"], percent)
        return {"frames": [str(frame) for frame in frames]}

    return render


def _edit(job: Job) -> Any:
    # A stand-in for the video: the real edit will use FFmpeg.
    video = job.folder / "video.json"
    video.write_text(json.dumps(job.results["render"]), encoding="utf-8")
    return {"video": str(video)}


def _final_approval(job: Job) -> Any:
    return {"video": job.results["edit"]["video"], "details": job.results["details"]}


def _publish(job: Job) -> Any:
    details = job.results["final_approval"]["details"]
    description = f"{details['description']}\n\n{job.input['code']}"
    video = Path(job.results["final_approval"]["video"])
    return {"youtube_id": job.modules.youtube.upload(video, details["title"], description)}


def _analytics(job: Job) -> Any:
    return job.modules.youtube.results(job.results["publish"]["youtube_id"])


FUNCTIONS: dict[str, StepFunction] = {
    "market_study": _ask_claude,
    "idea": _ask_claude,
    "fact_check": _ask_claude,
    "script": _ask_claude,
    "voice": _voice,
    "shot_list": _shot_list,
    "preview": _render(percent=25),
    "render": _render(percent=100),
    "edit": _edit,
    "details": _ask_claude,
    "final_approval": _final_approval,
    "publish": _publish,
    "analytics": _analytics,
}


def run_demo(show: Callable[[str], None] = print) -> FakeYouTube:
    """Runs the demo, and returns the fake channel with the uploaded video."""
    modules = fake_modules(ANSWERS)
    with tempfile.TemporaryDirectory(prefix="shorts-studio-demo-") as name:
        folder = Path(name)
        with closing(open_database(folder / "studio.db")) as connection:
            store = Store(connection)
            worker = Worker(store, FUNCTIONS, modules, folder)
            video = store.create_project("demo", "Demo video", [step.name for step in STEPS])
            show("Demo with fake tools. Nothing is sent to Claude, Azure or YouTube.\n")
            while step := store.current_step(video):
                if step.state == "needs_approval":
                    _approve(store, video, step.name)
                    show(f"  {step.name:<15} approved (by the demo, in your place)")
                elif not worker.run_next():
                    raise NotAllowed(f"The demo is stuck at {step.name}: {step.state}")
                else:
                    attempt = store.attempts(video, step.name)[-1]
                    show(f"  {step.name:<15} {attempt.error or attempt.state}")
            show("\nAll steps finished.")
    return modules.youtube


def _approve(store: Store, video: int, step: str) -> None:
    looked_at = step
    if STEP_BY_NAME[step].approval is Approval.BEFORE:
        looked_at = "final_approval"
    store.approve(video, step, store.attempts(video, looked_at)[-1].id, "Demo")
