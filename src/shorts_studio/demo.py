"""Sends a pretend video through every step, with the fake tools.

It shows that the pipeline works before the real steps exist. Nothing here is real content, and
nothing is kept: the files go in a temporary folder.
"""

import json
import tempfile
from collections.abc import Callable, Sequence
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from shorts_studio.chat import Talk
from shorts_studio.database import open_database
from shorts_studio.fakes import (
    FakeCompany,
    FakeEngine3D,
    FakeMusician,
    FakePages,
    FakeTextEngine,
    FakeYouTube,
)
from shorts_studio.modules import FRAMES_PER_SECOND, Modules, Shot
from shorts_studio.narration import narrate
from shorts_studio.paths import PRONUNCIATIONS
from shorts_studio.steps import CONCEPT_STEPS
from shorts_studio.store import NotAllowed, Store
from shorts_studio.storyboard import note_pictures
from shorts_studio.usage import Meter
from shorts_studio.worker import Job, StepFunction, Worker


def _idea(number: int, mark: int) -> dict[str, Any]:
    question = "Is this a good pretend question?"
    reason = "A pretend reason."
    marks = {"name": "demo", "question": question, "weight": 1, "mark": mark, "reason": reason}
    return {
        "title": f"Pretend idea {number}",
        "story": "This is not a real story. It shows how ideas will look.",
        "opening": "A pretend first image.",
        "end_point": "A pretend moment.",
        "caution": "Nothing here is a fact.",
        "score": mark * 10,
        "marks": [marks],
    }


def _claim(text: str, label: str, wording: str = "") -> dict[str, Any]:
    source = {
        "title": "A pretend page",
        "publisher": "Nobody",
        "url": "https://example.com/",
        "kind": "other website",
        "verdict": "supports",
        "passage": "A pretend passage that no page contains.",
        "origin": "",
    }
    return {
        "text": text,
        "label": label,
        "reason": "A pretend reason.",
        "note": "",
        "wording": wording,
        "sources": [source] if label != "unproven" else [],
        "passages_not_found": 0,
    }


ANSWERS = {
    "concept": {
        "folder": "",
        "name": "Pretend series",
        "summary": "A pretend series, to show how a new concept will look.",
        "why": "Nobody would watch it, because it does not exist.",
        "look": "Plain cartoon shapes in flat light.",
        "real_events": False,
        "shortest": 10,
        "longest": 20,
        "dialogue": True,
        "for_children": False,
        "examples": [{"title": "Pretend story", "story": "Something pretend happens."}],
        "scoring": [{"name": "demo", "question": "Is it a good pretend story?", "weight": 2}],
        "style_guide": "## Light\n\nIt always comes from the left.",
        "advice": {"idea": "- Pretend.", "script": "- Pretend in few words."},
        "first_theme": "A pretend theme",
        "others": [{"name": "Another one", "idea": "Also pretend.", "why_not": "Too similar."}],
        "steps": [step for step in CONCEPT_STEPS if step != "fact_check"],
    },
    "market_study": {"topics": ["Demo topic"]},
    "universe": {
        "folder": "",
        "name": "Pretend universe",
        "version": "1.0.0",
        "premise": "A pretend world, to show how a universe will look.",
        "law": "Everything here is pretend, so nothing casts a real shadow.",
        "style": "Plain shapes in flat light.",
        "why": "Viewers would recognize the flat light at once.",
        "anchors": ["The light always comes from the left."],
        "free": ["The hour of the day."],
        "palette": [
            {"name": "pretend-red", "hex": "#8E2F2A", "role": "accent"},
            {"name": "pretend-sand", "hex": "#EDE4D4", "role": "background"},
        ],
        "never": ["No real facts."],
        "others": [
            {"name": "Another one", "law": "Everything floats.", "why_not": "Everybody does it."}
        ],
        "advice": [],
    },
    "idea": {"ideas": [_idea(1, 9), _idea(2, 7), _idea(3, 4)]},
    "fact_check": {
        "claims": [
            _claim("This pretend claim is confirmed.", "confirmed"),
            _claim("This pretend claim is a legend.", "legend", "according to legend"),
            _claim("This pretend claim could not be proven.", "unproven"),
        ],
        "unopened": [],
        "read_on": "2026-01-01",
    },
    "script": {
        "language": "en",
        "source_note": "According to nobody",
        "characters": [{"id": "nobody", "name": "Nobody", "who": "A pretend person of 40"}],
        "lines": [
            {
                "id": "line-1",
                "speaker": "narrator",
                "spoken": "This is a pretend line about a pretend fact.",
                "on_screen": "Pretend text",
                "facts": [1],
                "not_a_fact_because": "",
                "warning": "",
            },
            {
                "id": "line-2",
                "speaker": "nobody",
                "spoken": "And this is a question, is it not?",
                "on_screen": "",
                "facts": [],
                "not_a_fact_because": "It is only a question.",
                "warning": "A pretend warning.",
            },
        ],
        "facts": {"1": _claim("This pretend claim is confirmed.", "confirmed")},
        "words": 17,
        "seconds": 7,
    },
    "details": {
        "title": "Demo video",
        "description": "The narrator and the characters have synthetic voices.",
    },
}


CASTING = "the voices"
ANSWERS[CASTING] = {
    "voices": [
        {"speaker": "narrator", "voice": 1, "why": "A pretend reason."},
        {"speaker": "nobody", "voice": 4, "why": "Another pretend reason."},
    ]
}


class DemoClaude:
    """Gives the same answer each time a step is run, so that steps can be retried."""

    def ask(self, prompt: str, schema: dict[str, Any], tools: Sequence[str] = ()) -> Any:
        subject = prompt if prompt in ANSWERS else CASTING
        talk = Talk(f"A pretend question about: {subject}")
        said = [
            {"type": "text", "text": "This is a pretend message. The real Claude is not asked."}
        ]
        talk.event({"message": {"content": said}})
        talk.answer(ANSWERS[subject])
        _pretend_use(subject)
        return ANSWERS[subject]


def _pretend_use(subject: str) -> None:
    """Made-up numbers for the Usage page. They only look different for each step."""
    size = 1 + sum(map(ord, subject)) % 7
    counts = {"inputTokens": 900 * size, "cacheCreationInputTokens": 21_000 * size}
    counts |= {"cacheReadInputTokens": 160_000 * size, "outputTokens": 4_000 * size}
    light = subject == CASTING
    used = {"pretend-small" if light else "pretend-large": counts | {"costUSD": 0.21 * size}}
    meter = Meter()
    meter.event(
        {"type": "result", "modelUsage": used, "duration_ms": 70_000 * size, "num_turns": size}
    )
    meter.close()


def demo_modules() -> Modules:
    return Modules(
        DemoClaude(),
        FakeCompany(),
        FakeEngine3D(),
        FakeYouTube(),
        FakePages(),
        FakeTextEngine(),
        (FakeMusician(),),
    )


def add_demo_video(store: Store, title: str = "Demo video") -> int:
    return store.create_project("demo", title, CONCEPT_STEPS, theme=title)


def _ask_claude(job: Job) -> Any:
    return job.modules.claude.ask(job.step, {"type": "object"})


def _voice(job: Job) -> Any:
    concept = SimpleNamespace(id="demo", longest=60, universe=None, world=lambda _: "")
    return narrate(job, concept, PRONUNCIATIONS)


def _shot_list(job: Job) -> Any:
    voice = job.results["voice"]
    shot = {
        "name": "shot-01",
        "start": 0,
        "seconds": voice["seconds"],
        "frames": round(voice["seconds"] * FRAMES_PER_SECOND),
        "said": " ".join(word["text"] for word in voice["words"]),
        "what": "A pretend person stands in a pretend street.",
        "why": "A pretend reason.",
        "place": "pretend_street",
        "light": "daylight",
        "camera": {"framing": "wide", "height": "eye", "move": "still", "target": "nobody"},
        "cast": [
            {"id": "nobody", "spot": "middle", "action": "stand", "faces": "camera", "goes_to": ""}
        ],
    }
    return {
        "seconds": shot["seconds"],
        "frames": shot["frames"],
        "cast": [{"id": "nobody", "model": "pretend_person", "who": "Nobody"}],
        "shots": [shot],
        "missing": ["A pretend cat"],
    }


def _storyboard(job: Job) -> Any:
    [shot] = job.results["shot_list"]["shots"]
    one_picture = Shot(shot["name"], 1 / FRAMES_PER_SECOND, scene={})
    [picture] = job.modules.engine.render(one_picture, job.folder / shot["name"], 40)
    note_pictures(job.folder, {shot["name"]: picture})
    return {"pictures": 1, "minutes": 0, "plan": job.results["shot_list"], "changes": []}


def _texts(job: Job) -> Any:
    return {"design": None, "summary": "", "review": None, "problem": None, "pictures": {}}


def _soundtrack(job: Job) -> Any:
    voice = job.results["voice"]
    order = {"description": "a pretend piece, one quiet note", "style": "ambient"}
    versions = []
    for seed in (1, 2):
        folder = job.folder / str(seed)
        folder.mkdir()
        made = job.modules.music[0].make(order, {"duration": voice["seconds"]}, seed, folder)
        versions.append({"audio": str(made), "points": seed, "notes": []})
    music = {"by": "ace-step", "order": order, "direction": "One quiet note.", "used": 0}
    sound = {"audio": voice["audio"], "seconds": voice["seconds"], "energies": [1]}
    sound["music"] = music | {"versions": versions}
    cue = {"effect": "pop", "at": 0.5, "to": 0.5, "loudness": "quiet", "why": "A pretend reason."}
    return sound | {"cues": [cue], "summary": "Only the voice.", "problem": None}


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


def _concept(job: Job) -> Any:
    # The names differ, so that several can be tried.
    return _ask_claude(job) | {"id": f"pretend_{job.project.id}"}


FUNCTIONS: dict[str, StepFunction] = {
    "concept": _concept,
    "market_study": _ask_claude,
    "universe": _ask_claude,
    "idea": _ask_claude,
    "fact_check": _ask_claude,
    "script": _ask_claude,
    "voice": _voice,
    "shot_list": _shot_list,
    "storyboard": _storyboard,
    "texts": _texts,
    "soundtrack": _soundtrack,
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
    modules = demo_modules()
    with tempfile.TemporaryDirectory(prefix="shorts-studio-demo-") as name:
        folder = Path(name)
        with closing(open_database(folder / "studio.db")) as connection:
            store = Store(connection)
            worker = Worker(store, FUNCTIONS, modules, folder)
            video = add_demo_video(store)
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
    choice = 0 if step == "idea" else None
    store.approve(video, step, store.attempt_to_approve(video, step).id, "Demo", choice)
