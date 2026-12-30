"""The pages and buttons of the dashboard."""

import json
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException

from shorts_studio import skill_log
from shorts_studio.azure_voice import AzureVoice
from shorts_studio.camera import FRAMINGS, HEIGHTS, MOVES
from shorts_studio.concepts import Concept
from shorts_studio.dashboard.security import OnlyFromDashboard
from shorts_studio.database import open_database
from shorts_studio.lessons import APP, FOR, LONGEST_LESSON, check
from shorts_studio.render import describe_progress
from shorts_studio.shots import LONGEST_WHAT, change_by_hand
from shorts_studio.steps import PUBLISH, REDONE_BY, STEP_BY_NAME, Approval
from shorts_studio.store import Attempt, NotAllowed, Project, StepStatus, Store
from shorts_studio.storyboard import pictures_of

HERE = Path(__file__).parent
LONGEST_THEME = 200
LONGEST_RESULT = 5000  # characters shown on the page

LABELS = {
    "market_study": "Market study",
    "idea": "Idea",
    "fact_check": "Fact check",
    "script": "Script",
    "voice": "Voice",
    "shot_list": "Shot list",
    "storyboard": "Storyboard",
    "preview": "Preview",
    "render": "Full render",
    "edit": "Edit",
    "details": "Publishing details",
    "final_approval": "Final approval",
    "publish": "Publish",
    "analytics": "Analytics",
}
STATES = {
    "waiting": "Not started",
    "queued": "Next in line",
    "not_built": "Not built yet",
    "running": "Running",
    "needs_approval": "Needs you",
    "done": "Done",
    "failed": "Failed",
    "refused": "Refused",
    "unknown": "Check YouTube",
    "outdated": "Will run again",
}
SKILL_STATES = {
    "planned": "Planned",
    "working": "Working",
    "delivered": "Delivered",
    "waiting": "Waiting",
    "stopped": "Stopped",
    "none": "No record",
}
# What the owner can ask to do again, when there is a choice.
REDO_LABELS = {
    "shot_list": "The plan: what happens, the places, the camera",
    "preview": "Only the 3D work: people, movements, light, details",
}
LESSON_GROUPS = {
    "idea": "Story ideas",
    "script": "Script",
    "shot_list": "Shot list",
    "preview": "3D scenes",
    "details": "Title and description",
    APP: "Needs a change of the app",
}
FOR_THE_OWNER = ("needs_approval", "failed", "refused", "unknown")


@dataclass(frozen=True)
class StepView:
    """A step as the pages show it."""

    name: str
    look: str  # a key of STATES
    is_current: bool
    can_retry: bool
    refusal: str | None  # why the owner refused the latest result
    attempts: list[Attempt]

    @property
    def label(self) -> str:
        return LABELS[self.name]

    @property
    def state(self) -> str:
        return STATES[self.look]


@dataclass(frozen=True)
class VideoView:
    project: Project
    steps: list[StepView]

    @property
    def current(self) -> StepView | None:
        return next((step for step in self.steps if step.is_current), None)

    @property
    def needs_owner(self) -> bool:
        return self.current is not None and self.current.look in FOR_THE_OWNER

    @property
    def finished_steps(self) -> int:
        return sum(step.look == "done" for step in self.steps)


def _look(status: StepStatus, is_current: bool, refusal: str | None, built: Collection[str]) -> str:
    unfinished = ("waiting", "failed", "needs_approval")
    if is_current and status.name not in built and status.state in unfinished:
        return "not_built"
    if status.out_of_date:
        return "outdated"
    if status.state == "failed" and refusal is not None:
        return "refused"
    if status.state == "waiting" and is_current:
        return "queued"
    return status.state


def _view(store: Store, project: Project, built: Collection[str]) -> VideoView:
    current = store.current_step(project.id)
    steps = []
    for status in store.steps(project.id):
        is_current = status == current
        refusal = store.last_refusal(project.id, status.name)
        steps.append(
            StepView(
                name=status.name,
                look=_look(status, is_current, refusal, built),
                is_current=is_current,
                can_retry=store.can_retry(project.id, status.name),
                refusal=refusal,
                attempts=store.attempts(project.id, status.name)[::-1],
            )
        )
    return VideoView(project, steps)


def _progress(data: Path, view: VideoView) -> str:
    """How far the step that runs now has come, when it makes pictures."""
    step = view.current
    if not step or step.name not in ("storyboard", "preview", "render") or step.look != "running":
        return ""
    number = step.attempts[0].number
    return describe_progress(data / "videos" / str(view.project.id) / step.name / str(number))


@dataclass(frozen=True)
class Storyboard:
    """A shot list with the pictures that are ready."""

    number: int  # of the storyboard's attempt
    plan: dict[str, Any]
    plan_id: int  # the attempt of the shot list
    pictures: Collection[str]  # names of shots


def _storyboards(folder: Path, view: VideoView) -> dict[int, Storyboard]:
    steps = {step.name: step for step in view.steps}
    if "storyboard" not in steps:
        return {}
    plans = {attempt.id: attempt.output for attempt in steps["shot_list"].attempts}
    found = {}
    for attempt in steps["storyboard"].attempts:
        plan_id = attempt.input["uses_attempts"]["shot_list"]
        pictures = pictures_of(folder / "storyboard" / str(attempt.number))
        found[attempt.number] = Storyboard(attempt.number, plans[plan_id], plan_id, pictures.keys())
    return found


async def _form(request: Request) -> dict[str, str]:
    return {name: str(value) for name, value in (await request.form()).items()}


@dataclass(frozen=True)
class SkillView:
    """A task of one or more skills, as the page shows it."""

    label: str  # the step
    work: str
    skills: Sequence[str]
    state: str  # a key of SKILL_STATES
    delivered: str = ""
    opened: Sequence[str] = ()

    @property
    def shown_state(self) -> str:
        return SKILL_STATES[self.state]


def _skill_views(folder: Path, step: StepView) -> dict[int, list[SkillView]]:
    """What the skills did in each attempt of a step."""
    views = {}
    for attempt in step.attempts:
        made = []
        for entry in skill_log.read(folder / step.name / str(attempt.number)):
            state = entry.get("state")
            if state not in SKILL_STATES or (state == "working" and attempt.state != "running"):
                state = "stopped"  # the app was closed
            task = skill_log.TASKS[entry["task"]]
            made.append(
                SkillView(
                    step.label,
                    task.work,
                    entry.get("skills", task.skills),
                    state,
                    entry.get("delivered", ""),
                    entry.get("opened", ()),
                )
            )
        views[attempt.number] = made
    return views


def _overview(
    view: VideoView, concept: Concept | None, made: Mapping[str, Mapping[int, list[SkillView]]]
) -> list[SkillView]:
    """Every task of the video: what the latest attempts did, then what is still to come."""
    rows = []
    for step in view.steps:
        latest = made[step.name].get(step.attempts[0].number, []) if step.attempts else []
        if step.look in ("outdated", "queued"):
            latest = []
        rows += latest
        seen = {row.work for row in latest}
        # "Done" without a note means that the task was not needed, or that an old version ran.
        state = "none" if step.look in ("done", "needs_approval") else "planned"
        rows += [
            SkillView(step.label, task.work, task.skills_for(concept), state)
            for _, task in skill_log.planned([step.name], concept)
            if task.work not in seen
        ]
    return rows


def _chosen_title(attempt: Attempt | None, choice: int | None) -> str:
    ideas = attempt.output["ideas"] if attempt else []
    if choice is None or not 0 <= choice < len(ideas):
        raise NotAllowed("Choose one of the ideas")
    return ideas[choice]["title"]


def _pretty(value: Any) -> str:
    text = json.dumps(value, indent=2, ensure_ascii=False)
    if len(text) > LONGEST_RESULT:
        text = text[:LONGEST_RESULT] + "\n… (the rest is not shown)"
    return text


def _local_time(saved: str) -> str:
    return datetime.fromisoformat(saved).astimezone().strftime("%d %b %Y, %H:%M:%S")


def create_app(
    database: Path,
    address: str,
    concepts: Mapping[str, Concept],
    worker_is_on: Callable[[], bool],
    demo: bool = False,
    problems: Sequence[str] = (),
    built: Collection[str] = tuple(LABELS),
) -> OnlyFromDashboard:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    pages = Jinja2Templates(directory=HERE / "templates")
    pages.env.filters |= {"pretty": _pretty, "local_time": _local_time}
    pages.env.globals |= {
        "demo": demo,
        "worker_is_on": worker_is_on,
        "concepts": concepts,
        "problems": problems,
        "longest_theme": LONGEST_THEME,
        "longest_what": LONGEST_WHAT,
        "cameras": {"framing": FRAMINGS, "height": HEIGHTS, "move": MOVES},
        "redone_by": REDONE_BY,
        "redo_labels": REDO_LABELS,
    }

    @contextmanager
    def open_store() -> Iterator[Store]:
        # SQLite connections stay in one thread, so each request opens its own.
        with closing(open_database(database)) as connection:
            yield Store(connection)

    def page(request: Request, name: str, status: int = 200, **values: Any) -> HTMLResponse:
        values["form_token"] = getattr(request.state, "form_token", "")
        return pages.TemplateResponse(request, name, values, status_code=status)

    def problem(request: Request, status: int, message: str) -> HTMLResponse:
        video = request.path_params.get("video", "")
        back = f"/videos/{video}" if status == 409 and video else "/"
        return page(request, "problem.html", status, message=message, back=back)

    @app.exception_handler(NotAllowed)
    def not_allowed(request: Request, error: NotAllowed) -> Response:
        return problem(request, 409, str(error))

    @app.exception_handler(LookupError)
    def not_found(request: Request, error: LookupError) -> Response:
        return problem(request, 404, "This video, step or lesson does not exist")

    @app.exception_handler(HTTPException)
    def wrong_address(request: Request, error: HTTPException) -> Response:
        return problem(request, error.status_code, "This page does not exist")

    def to_video(video: int) -> RedirectResponse:
        return RedirectResponse(f"/videos/{video}", 303)

    @app.get("/")
    def videos(request: Request) -> Response:
        with open_store() as store:
            views = [_view(store, project, built) for project in reversed(store.projects())]
        views.sort(key=lambda view: not view.needs_owner)
        return page(request, "videos.html", videos=views)

    @app.get("/videos/{video}")
    def video_page(request: Request, video: int) -> Response:
        with open_store() as store:
            view = _view(store, store.project(video), built)
            by_hand = store.facts_by_hand(video)
            voice_use = store.voice_use()
            to_approve = None
            progress = _progress(database.parent, view)
            folder = database.parent / "videos" / str(video)
            made = {step.name: _skill_views(folder, step) for step in view.steps}
            storyboards = _storyboards(folder, view)
            if view.current and view.current.look == "needs_approval":
                to_approve = store.attempt_to_approve(video, view.current.name)
            elif view.current and view.current.name == PUBLISH and view.current.look == "failed":
                to_approve = store.attempt_to_approve(video, PUBLISH)
        return page(
            request,
            "video.html",
            video=view,
            to_approve=to_approve,
            by_hand=by_hand,
            progress=progress,
            skills=_overview(view, concepts.get(view.project.concept), made),
            skills_of=made,
            storyboards=storyboards,
            kit=concepts[view.project.concept].kit if view.project.concept in concepts else None,
            voice_use=voice_use,
            voice_limits={AzureVoice.service: AzureVoice.monthly_limit},
            confirms=bool(view.current)
            and STEP_BY_NAME[view.current.name].approval is Approval.BEFORE,
        )

    @app.get("/videos/{video}/voice/{number}")
    def hear(video: int, number: int) -> Response:
        with open_store() as store:
            attempts = store.attempts(video, "voice")
        if not 1 <= number <= len(attempts) or not attempts[number - 1].output:
            raise LookupError("There is no such audio")
        audio = Path(attempts[number - 1].output["audio"])
        if not audio.is_file():
            raise LookupError("The audio was deleted")
        with audio.open("rb") as file:
            kind = "audio/wav" if file.read(4) == b"RIFF" else "audio/mpeg"
        return FileResponse(audio, media_type=kind)

    @app.get("/videos/{video}/{step}/{number}/video")
    def watch(video: int, step: str, number: int) -> Response:
        if step not in ("preview", "edit", "final_approval"):
            raise LookupError("This step makes no video")
        with open_store() as store:
            attempts = store.attempts(video, step)
        output = attempts[number - 1].output if 1 <= number <= len(attempts) else None
        if not output or "video" not in output or not Path(output["video"]).is_file():
            raise LookupError("There is no such video")
        return FileResponse(output["video"], media_type="video/mp4")

    @app.get("/videos/{video}/storyboard/{number}/{shot}")
    def drawing(video: int, number: int, shot: str) -> Response:
        """The picture of a shot. The address names the shot, and the app knows the file."""
        with open_store() as store:
            store.project(video)
        attempt = database.parent / "videos" / str(video) / "storyboard" / str(number)
        path = pictures_of(attempt).get(shot)
        if path is None:
            raise LookupError("There is no such picture")
        return FileResponse(path, media_type="image/png")

    @app.post("/videos/{video}/storyboard/change")
    def change_shots(video: int, form: Annotated[dict[str, str], Depends(_form)]) -> Response:
        """The owner corrects shots by hand. Only their pictures are made again."""
        with open_store() as store:
            concept = concepts.get(store.project(video).concept)
            attempts = store.attempts(video, "shot_list")
            shown = next((a for a in attempts if str(a.id) == form.get("attempt")), None)
            if concept is None or shown is None or not shown.output:
                raise NotAllowed("These shots cannot be changed. Reload the page and look again")
            plan, changed = change_by_hand(shown.output, concept.kit, form)
            store.save_edit(video, "shot_list", shown.id, plan, changed)
        return to_video(video)

    @app.get("/videos/{video}/render/{number}/{shot}")
    def picture(video: int, number: int, shot: int) -> Response:
        """One picture from the middle of a shot, at its full size."""
        with open_store() as store:
            attempts = store.attempts(video, "render")
        output = attempts[number - 1].output if 1 <= number <= len(attempts) else None
        shots = output.get("shots", []) if output else []
        if not 1 <= shot <= len(shots):
            raise LookupError("There is no such picture")
        chosen = shots[shot - 1]
        path = Path(chosen["folder"]) / f"frame_{(chosen['frames'] + 1) // 2:04}.png"
        if not path.is_file():
            raise LookupError("The picture was deleted")
        return FileResponse(path, media_type="image/png")

    @app.post("/videos/{video}/{step}/approve")
    def approve(
        video: int,
        step: str,
        attempt: Annotated[int, Form()],
        choice: Annotated[int | None, Form()] = None,
        note: Annotated[str, Form()] = "",
    ) -> Response:
        with open_store() as store:
            title = None
            if step == "idea":
                title = _chosen_title(store.attempt_to_approve(video, step), choice)
            store.approve(video, step, attempt, note.strip(), choice=choice, new_title=title)
        return to_video(video)

    @app.post("/videos/{video}/{step}/refuse")
    def refuse(
        video: int,
        step: str,
        attempt: Annotated[int, Form()],
        note: Annotated[str, Form()] = "",
        redo: Annotated[str, Form()] = "",
    ) -> Response:
        if not note.strip():
            raise NotAllowed("Say what should change, so the next try can be better")
        again = REDONE_BY.get(step, ())
        if redo and redo not in again:
            raise NotAllowed("Choose what should be done again")
        redo = redo or next(iter(again), "")
        with open_store() as store:
            store.reject(video, step, attempt, note.strip(), redo or None)
            if redo:
                store.retry(video, redo)
        return to_video(video)

    @app.post("/videos/{video}/fact_check/confirm")
    def confirm_fact(
        video: int,
        attempt: Annotated[int, Form()],
        claim: Annotated[int, Form()],
        note: Annotated[str, Form()] = "",
    ) -> Response:
        with open_store() as store:
            store.confirm_fact(video, attempt, claim, note)
        return to_video(video)

    @app.post("/videos/{video}/{step}/retry")
    def retry(video: int, step: str) -> Response:
        with open_store() as store:
            store.retry(video, step)
        return to_video(video)

    @app.post("/videos")
    def add_video(concept: Annotated[str, Form()], theme: Annotated[str, Form()] = "") -> Response:
        theme = " ".join(theme.split())
        if concept not in concepts:
            raise NotAllowed("This concept does not exist")
        if not theme or len(theme) > LONGEST_THEME:
            raise NotAllowed(f"Type a theme of 1 to {LONGEST_THEME} characters")
        with open_store() as store:
            video = store.create_project(concept, theme, concepts[concept].steps, theme=theme)
        return to_video(video)

    @app.get("/lessons")
    def lessons(request: Request) -> Response:
        with open_store() as store:
            learned, waiting = store.lessons(), len(store.notes_to_learn())
        # A concept that is missing or has a mistake still shows its lessons.
        names = {lesson.concept: lesson.concept for lesson in learned}
        names |= {concept.id: concept.name for concept in concepts.values()}
        return page(
            request,
            "lessons.html",
            lessons=learned,
            names=names,
            waiting=waiting,
            groups=LESSON_GROUPS,
            longest=LONGEST_LESSON,
        )

    @app.post("/lessons")
    def add_lesson(
        concept: Annotated[str, Form()],
        step: Annotated[str, Form()],
        text: Annotated[str, Form()] = "",
    ) -> Response:
        if concept not in concepts or step not in FOR or step == APP:
            raise NotAllowed("Choose a concept and what the lesson is for")
        with open_store() as store:
            store.add_lesson(concept, step, check(text))
        return RedirectResponse("/lessons", 303)

    @app.post("/lessons/{lesson}/change")
    def change_lesson(lesson: int, text: Annotated[str, Form()] = "") -> Response:
        with open_store() as store:
            store.change_lesson(lesson, check(text))
        return RedirectResponse("/lessons", 303)

    @app.post("/lessons/{lesson}/delete")
    def delete_lesson(lesson: int) -> Response:
        with open_store() as store:
            store.delete_lesson(lesson)
        return RedirectResponse("/lessons", 303)

    return OnlyFromDashboard(app, address)
