"""The pages and buttons of the dashboard."""

import json
import shutil
import textwrap
import threading
from collections.abc import Callable, Collection, Iterator, Mapping, MutableMapping, Sequence
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlencode

from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException

from shorts_studio import (
    chat,
    folders,
    look_web,
    looks,
    parts,
    publish_kit,
    series,
    skill_log,
    soundtrack,
    styles,
    usage,
)
from shorts_studio.azure_voice import AzureVoice
from shorts_studio.concept_step import LONGEST_THEME, adoption, check_free
from shorts_studio.concepts import STYLE_VERSION, Concept, load_concept
from shorts_studio.dashboard import usage_page
from shorts_studio.dashboard.connection import ClaudeConnection
from shorts_studio.dashboard.security import OnlyFromDashboard
from shorts_studio.database import open_database
from shorts_studio.folders import FolderError, Folders
from shorts_studio.lessons import APP, FOR, LONGEST_LESSON, check
from shorts_studio.render import describe_progress
from shorts_studio.steps import (
    CONCEPT,
    PUBLISH,
    REDONE_BY,
    STEP_BY_NAME,
    Approval,
    attempt_folder,
)
from shorts_studio.store import (
    SHOTS,
    Attempt,
    LookRequest,
    NewConcept,
    NotAllowed,
    Project,
    StepStatus,
    Store,
)
from shorts_studio.storyboard import pictures_of, plan_of
from shorts_studio.styles import Style
from shorts_studio.universe import BIBLE, Universe, describe
from shorts_studio.universe_step import STEP as UNIVERSE
from shorts_studio.worker import looks_folder

HERE = Path(__file__).parent
NEW_CONCEPT = "+"  # in the list of concepts; no concept can have this name
LONGEST_WISH = 500  # characters, for one shot
LONGEST_LOOK_WISH = 1000
LONGEST_TITLE = 60  # until a story is chosen; the page shows the whole theme below it
PICTURES_OF_A_UNIVERSE = 6
LONGEST_RESULT = 5000  # characters shown on the page

LABELS = {
    "concept": "Concept",
    "market_study": "Market study",
    "universe": "Universe",
    "idea": "Idea",
    "fact_check": "Fact check",
    "script": "Script",
    "voice": "Voice",
    "shot_list": "Shot list",
    "storyboard": "Storyboard",
    "texts": "Texts on screen",
    "soundtrack": "Soundtrack",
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
    "texts": "Only the texts: captions, countdown, source note, how they look and move",
    "soundtrack": "Only the sound: music and effects under the voice",
    "voice": "The voices. This changes the length of the shots, so the 3D work starts again",
}
LESSON_GROUPS = {
    "idea": "Story ideas",
    "script": "Script",
    "shot_list": "Shot list",
    "preview": "3D scenes",
    "texts": "Texts on screen",
    "soundtrack": "Music and sound effects",
    "details": "Title and description",
    APP: "Needs a change of the app",
}
FOR_THE_OWNER = ("needs_approval", "failed", "refused", "unknown")
STEPS_WITH_PICTURES = ("storyboard", "preview", "render")
SHOWS_PROGRESS = (*STEPS_WITH_PICTURES, "texts", "soundtrack", "final_approval")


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

    @property
    def status(self) -> str:
        """The step and its state in one line, such as "Script: needs you"."""
        return f"{self.label}: {self.state[0].lower()}{self.state[1:]}"


@dataclass(frozen=True)
class VideoView:
    project: Project
    steps: list[StepView]
    still: Path | None = None  # its newest first picture, for the poster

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


def _still(folder: Path, steps: Sequence[StepView]) -> Path | None:
    """The first shot in the newest pictures of a video. Old pictures may have been deleted."""
    attempts = [a for step in steps if step.name in STEPS_WITH_PICTURES for a in step.attempts]
    for attempt in sorted(attempts, key=lambda attempt: attempt.id, reverse=True):
        if attempt.step == "storyboard":
            pictures = pictures_of(folder / "storyboard" / str(attempt.number))
            path = next((pictures[name] for name in sorted(pictures) if name[:5] == "shot-"), None)
        else:
            shots = (attempt.output or {}).get("shots")
            path = _middle_picture(shots[0]) if shots else None
        if path and path.is_file():
            return path
    return None


def _middle_picture(shot: Mapping[str, Any]) -> Path:
    return Path(shot["folder"]) / f"frame_{(shot['frames'] + 1) // 2:04}.png"


def _view(store: Store, project: Project, built: Collection[str], data: Path) -> VideoView:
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
    return VideoView(project, steps, _still(data / "videos" / str(project.id), steps))


@dataclass(frozen=True)
class Group:
    """Videos that share a tab on the first page."""

    id: str
    name: str
    nothing: str  # what an empty tab says
    videos: list[VideoView]


def _groups(views: Sequence[VideoView]) -> list[Group]:
    """The videos by who has to act."""
    waiting = [view for view in views if view.needs_owner]
    working = [view for view in views if view.current and not view.needs_owner]
    finished = [view for view in views if not view.current]
    return [
        Group("waiting", "Waiting for you", "Nothing waits for you.", waiting),
        Group("production", "In production", "Nothing is being made now.", working),
        Group("finished", "Finished", "No video is finished yet.", finished),
    ]


def _progress(data: Path, view: VideoView) -> str:
    """How far the step that runs now has come, when it can take long."""
    step = view.current
    if not step or step.name not in SHOWS_PROGRESS or step.look != "running":
        return ""
    number = step.attempts[0].number
    return describe_progress(data / "videos" / str(view.project.id) / step.name / str(number))


@dataclass(frozen=True)
class Storyboard:
    """A shot list with the pictures that are ready."""

    number: int  # of the storyboard's attempt
    plan: dict[str, Any]
    pictures: Collection[str]  # names of shots, and "before-0" for the changes
    result: Mapping[str, Any]  # empty while it is being made

    def changes(self, shot: str) -> list[dict[str, Any]]:
        """What was changed in a shot, or in the whole plan if the name is empty."""
        return [change for change in self.result.get("changes", []) if change["shot"] == shot]


def _storyboards(folder: Path, view: VideoView) -> dict[int, Storyboard]:
    steps = {step.name: step for step in view.steps}
    if "storyboard" not in steps:
        return {}
    plans = {attempt.id: attempt.output for attempt in steps["shot_list"].attempts}
    found = {}
    for attempt in steps["storyboard"].attempts:
        result = attempt.output or {}
        place = folder / "storyboard" / str(attempt.number)
        # While Claude corrects the shots, the words must be those of the pictures on the page.
        plan = result.get("plan") or plan_of(place)
        plan = plan or plans[attempt.input["uses_attempts"]["shot_list"]]
        pictures = pictures_of(place)
        found[attempt.number] = Storyboard(attempt.number, plan, pictures.keys(), result)
    return found


@dataclass(frozen=True)
class LookView:
    """A request for new looks, with what Claude has done for it."""

    request: LookRequest
    skills: list[SkillView]
    progress: str
    in_use: str  # the key of the look that new videos get, if it is one of these


@dataclass(frozen=True)
class UniverseView:
    """A universe, the concepts that share it and the newest pictures of their videos."""

    id: str
    world: dict[str, Any]
    concepts: list[str]  # their names
    videos: list[VideoView]
    bible: str
    asked: list[LookView]  # the requests for a new look, the newest first
    can_ask: bool  # one of its videos has scenes to show the looks on


def _look_in_use(asked: LookRequest, folder: Path, universe: Universe) -> str:
    current = styles.load(universe.folder)
    keys = [look["key"] for look in (asked.output or {}).get("looks", [])]
    if current is None:
        return ""
    mine = (key for key in keys if looks.saved_as(folder, key, universe.folder) == current.version)
    return next(mine, "")


def _look_views(store: Store, data: Path, universe: Universe) -> list[LookView]:
    """The newest first."""
    views = []
    for asked in reversed(store.look_requests(universe.id)):
        folder, runs = looks_folder(data, universe.id, asked.id), asked.state == "running"
        made = _skills_in(folder, "", runs)
        progress = describe_progress(folder) if runs else ""
        views.append(LookView(asked, made, progress, _look_in_use(asked, folder, universe)))
    return views


def _video_for_looks(store: Store, views: Sequence[VideoView], concepts: Collection[str]) -> int:
    """The newest video whose scenes can show new looks, or 0. The views come newest first."""
    mine = [view.project for view in views if view.project.concept in concepts]
    return next((p.id for p in mine if looks.scenes_of(store.made(p.id))), 0)


def _universes(
    concepts: Sequence[Concept], views: Sequence[VideoView], store: Store, data: Path
) -> list[UniverseView]:
    """Every installed universe. The videos come with the newest first."""
    found = {concept.universe.id: concept.universe for concept in concepts if concept.universe}
    made = []
    for universe in found.values():
        shared = {c.id: c.name for c in concepts if c.universe and c.universe.id == universe.id}
        shown = [view for view in views if view.still and view.project.concept in shared]
        world = describe(universe.folder)
        if universe.look:
            world["new_look"] = asdict(universe.look)
        if saved := next((c.saved_style for c in concepts if c.universe is universe), None):
            world["saved_style"] = saved
            others = [one for one in styles.versions(universe.folder) if one != saved.version]
            world["other_styles"] = [styles.load(universe.folder, one) for one in others[::-1]]
            world["rules_changed"] = styles.rules_note(universe.folder).get("changes", [])
            world.pop("new_look", None)  # the saved style replaces it
        path = universe.folder / BIBLE
        bible = path.read_text(encoding="utf-8") if path.is_file() else ""
        made.append(
            UniverseView(
                universe.id,
                world,
                [*shared.values()],
                shown[:PICTURES_OF_A_UNIVERSE],
                bible,
                _look_views(store, data, universe),
                bool(_video_for_looks(store, views, shared)),
            )
        )
    return made


def _new_style(store: Store, project: Project, concepts: Mapping[str, Concept]) -> Style | None:
    """The current style of the universe, if this video has another one and may still change."""
    concept = concepts.get(project.concept)
    if concept is None or concept.saved_style is None:
        return None
    if not (store.can_retry(project.id, SHOTS) and store.step(project.id, SHOTS).finished):
        return None
    shots = store.attempts(project.id, SHOTS)[-1].output
    has_it = shots.get(STYLE_VERSION) == concept.saved_style.version
    return None if has_it else concept.saved_style


@dataclass(frozen=True)
class Talk:
    """Where one conversation with Claude is kept."""

    at: str  # its name in an address
    label: str
    folder: Path
    is_running: bool


def _conversation(talks: Sequence[Talk], at: str, seen: str, after: int | None) -> dict[str, Any]:
    """What the panel beside the page shows. The newest talk comes first."""
    chats = {talk.at: talk for talk in talks if (talk.folder / chat.FILE).is_file()}
    at = at or next(iter(chats), "")
    if at and at not in chats:
        raise LookupError("There is no such conversation")
    messages, following, skipped = (
        chat.read(chats[at].folder, after if seen == at else None) if at else ([], 0, 0)
    )
    return {
        "at": at,
        "running": bool(at) and chats[at].is_running,
        "messages": messages,
        "next": following,
        "skipped": skipped,
        "chats": [{"at": talk.at, "label": talk.label} for talk in chats.values()],
    }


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
    spent: usage.Usage | None = None

    @property
    def used(self) -> str:
        return usage.describe(self.spent)

    @property
    def shown_state(self) -> str:
        return SKILL_STATES[self.state]


def _skill_views(folder: Path, step: StepView) -> dict[int, list[SkillView]]:
    """What the skills did in each attempt of a step."""
    views = {}
    for attempt in step.attempts:
        place = attempt_folder(folder, step.name, attempt.number)
        views[attempt.number] = _skills_in(place, step.label, attempt.state == "running")
    return views


def _skills_in(folder: Path, label: str, is_running: bool) -> list[SkillView]:
    made = []
    for entry in skill_log.read(folder):
        state = entry.get("state")
        if state not in SKILL_STATES or (state == "working" and not is_running):
            state = "stopped"  # the app was closed
        task = skill_log.TASKS[entry["task"]]
        made.append(
            SkillView(
                label,
                task.work,
                entry.get("skills", task.skills),
                state,
                entry.get("delivered", ""),
                entry.get("opened", ()),
                entry.get("usage"),
            )
        )
    return made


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


def _used_in_all(made: Mapping[str, Mapping[int, list[SkillView]]]) -> str:
    """What Claude used for a video, with every attempt, also the refused ones."""
    tasks = [task for attempts in made.values() for tasks in attempts.values() for task in tasks]
    return usage.describe(usage.add_up([task.spent for task in tasks]))


def _chosen_title(attempt: Attempt | None, choice: int | None) -> str:
    ideas = attempt.output["ideas"] if attempt else []
    if choice is None or not 0 <= choice < len(ideas):
        raise NotAllowed("Choose one of the ideas")
    return ideas[choice]["title"]


def _short_title(theme: str) -> str:
    title = textwrap.shorten(theme, LONGEST_TITLE, placeholder="…")
    # One very long word leaves nothing else.
    return title if title != "…" else f"{theme[: LONGEST_TITLE - 1]}…"


def _new_concept(shown: Attempt | None, attempt: int, *places: Path) -> NewConcept:
    if shown is None or shown.id != attempt or not shown.output:
        raise NotAllowed("This is not the latest version. Reload the page and look again")
    check_free(shown.output["id"], *places)
    new = adoption(shown.output)
    return replace(new, title=_short_title(new.theme))


def _pretty(value: Any) -> str:
    text = json.dumps(value, indent=2, ensure_ascii=False)
    if len(text) > LONGEST_RESULT:
        text = text[:LONGEST_RESULT] + "\n… (the rest is not shown)"
    return text


def _shot_name(name: str) -> str:
    """The name that the owner sees: "Shot 11" for "shot-11"."""
    kind, _, number = name.partition("-")
    return f"Shot {int(number)}" if kind == "shot" and number.isdecimal() else name


def _local_time(saved: str) -> str:
    return datetime.fromisoformat(saved).astimezone().strftime("%d %b %Y, %H:%M:%S")


def create_app(
    database: Path,
    address: str,
    concepts: MutableMapping[str, Concept],
    worker_is_on: Callable[[], bool],
    demo: bool = False,
    problems: Sequence[str] = (),
    built: Collection[str] = tuple(LABELS),
    check_login: Callable[[], None] | None = None,
) -> OnlyFromDashboard:
    """`database` is in the folder that holds everything the app makes, also the concepts."""
    home = Folders(database.parent)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    connection = ClaudeConnection(check_login)
    window = threading.Lock()  # one folder window at a time
    pages = Jinja2Templates(directory=HERE / "templates")
    pages.env.filters |= {
        "pretty": _pretty,
        "local_time": _local_time,
        "shot_name": _shot_name,
        "where_and_when": parts.where_and_when,
        "value_of": usage_page.value_of,
        "short": usage_page.short,
        "length_of_time": usage_page.length,
    }
    pages.env.globals |= {
        "demo": demo,
        "worker_is_on": worker_is_on,
        "connection": connection.look,
        "concepts": concepts,
        "problems": problems,
        # A copy: the worker can add a concept while a page is drawn.
        "every_concept": lambda: [*concepts.values()],
        "new_concept": NEW_CONCEPT,
        "longest_theme": LONGEST_THEME,
        "longest_wish": LONGEST_WISH,
        "longest_look_wish": LONGEST_LOOK_WISH,
        "redone_by": REDONE_BY,
        "redo_labels": REDO_LABELS,
        "step_labels": LABELS,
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
        if request.url.path.startswith("/settings"):
            back = "/settings"
        return page(request, "problem.html", status, message=message, back=back)

    @app.exception_handler(NotAllowed)
    def not_allowed(request: Request, error: NotAllowed) -> Response:
        return problem(request, 409, str(error))

    @app.exception_handler(FolderError)
    def folder_refused(request: Request, error: FolderError) -> Response:
        return problem(request, 409, str(error))

    @app.exception_handler(LookupError)
    def not_found(request: Request, error: LookupError) -> Response:
        return problem(request, 404, "This video, step or lesson does not exist")

    @app.exception_handler(HTTPException)
    def wrong_address(request: Request, error: HTTPException) -> Response:
        return problem(request, error.status_code, "This page does not exist")

    def to_video(video: int) -> RedirectResponse:
        return RedirectResponse(f"/videos/{video}", 303)

    @app.get("/connection")
    def claude_connection() -> dict[str, str]:
        return connection.look()

    @app.get("/")
    def videos(request: Request) -> Response:
        with open_store() as store:
            projects = reversed(store.projects())
            views = [_view(store, project, built, database.parent) for project in projects]
        return page(request, "videos.html", groups=_groups(views))

    @app.get("/videos/{video}")
    def video_page(request: Request, video: int) -> Response:
        with open_store() as store:
            view = _view(store, store.project(video), built, database.parent)
            by_hand = store.facts_by_hand(video)
            voice_use = store.voice_use()
            to_approve = None
            progress = _progress(database.parent, view)
            folder = database.parent / "videos" / str(video)
            made = {step.name: _skill_views(folder, step) for step in view.steps}
            storyboards = _storyboards(folder, view)
            new_style = _new_style(store, view.project, concepts)
            kit = None
            if any(s.name == publish_kit.APPROVAL and s.look == "done" for s in view.steps):
                kit = publish_kit.read(folder / publish_kit.FOLDER, view.project)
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
            used_in_all=_used_in_all(made),
            chat_address=f"/videos/{video}/chat",
            storyboards=storyboards,
            kit=kit,
            new_style=new_style,
            voice_use=voice_use,
            voice_limits={AzureVoice.service: AzureVoice.monthly_limit},
            confirms=bool(view.current)
            and STEP_BY_NAME[view.current.name].approval is Approval.BEFORE,
        )

    @app.get("/videos/{video}/chat")
    def conversation(
        video: int, at: str = "", seen: str = "", after: int | None = None
    ) -> dict[str, Any]:
        """The messages between the app and Claude in one attempt, such as "script/2".

        Without `at`, the newest attempt. `after` continues the attempt that the page has `seen`.
        """
        with open_store() as store:
            tries = [a for step in store.steps(video) for a in store.attempts(video, step.name)]
        folder = database.parent / "videos" / str(video)
        tries.sort(key=lambda attempt: attempt.id, reverse=True)
        talks = [
            Talk(
                f"{attempt.step}/{attempt.number}",
                f"{LABELS[attempt.step]}, attempt {attempt.number}",
                attempt_folder(folder, attempt.step, attempt.number),
                attempt.state == "running",
            )
            for attempt in tries
        ]
        return _conversation(talks, at, seen, after)

    @app.get("/videos/{video}/still")
    def still(video: int) -> Response:
        with open_store() as store:
            path = _view(store, store.project(video), built, database.parent).still
        if path is None:
            raise LookupError("This video has no picture yet")
        return FileResponse(path, media_type="image/png")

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

    @app.get("/videos/{video}/soundtrack/{number}/sound")
    def hear_the_soundtrack(video: int, number: int) -> Response:
        with open_store() as store:
            attempts = store.attempts(video, "soundtrack")
        output = attempts[number - 1].output if 1 <= number <= len(attempts) else None
        if not output or not Path(output["audio"]).is_file():
            raise LookupError("There is no such audio")
        return FileResponse(output["audio"], media_type="audio/wav")

    @app.get("/videos/{video}/soundtrack/{number}/music/{version}")
    def hear_the_music(video: int, number: int, version: int) -> Response:
        """One version of the music, without the voice."""
        with open_store() as store:
            attempts = store.attempts(video, "soundtrack")
        output = attempts[number - 1].output if 1 <= number <= len(attempts) else None
        versions = ((output or {}).get("music") or {}).get("versions", [])
        if not 1 <= version <= len(versions):
            raise LookupError("There is no such music")
        path = Path(versions[version - 1]["audio"])
        if not path.is_file():
            raise LookupError("The music was deleted")
        return FileResponse(path, media_type="audio/wav")

    @app.post("/videos/{video}/soundtrack/music")
    def change_the_music(
        video: int, attempt: Annotated[int, Form()], answer: Annotated[str, Form()]
    ) -> Response:
        """The owner takes the other version, or decides whether the series has music."""
        with open_store() as store:
            made = store.attempts(video, "soundtrack")
            if not made or made[-1].id != attempt or not made[-1].output:
                raise NotAllowed("This is not the latest version. Reload the page and look again")
            if not store.can_retry(video, "soundtrack"):
                raise NotAllowed("Wait until this video's current step has finished")
            concept = store.project(video).concept
            soundtrack.wish(database.parent, video, concept, made[-1].output, answer)
            store.retry(video, "soundtrack")
        return to_video(video)

    @app.get("/videos/{video}/{step}/{number}/video")
    def watch(video: int, step: str, number: int) -> Response:
        if step not in ("storyboard", "preview", "edit", "final_approval"):
            raise LookupError("This step makes no video")
        with open_store() as store:
            attempts = store.attempts(video, step)
        output = attempts[number - 1].output if 1 <= number <= len(attempts) else None
        if not output or not output.get("video") or not Path(output["video"]).is_file():
            raise LookupError("There is no such video")
        return FileResponse(output["video"], media_type="video/mp4")

    @app.get("/videos/{video}/kit/video")
    def video_to_post(video: int) -> Response:
        """The copy to post, under its own name."""
        with open_store() as store:
            kit = publish_kit.read(_kit_folder(video), store.project(video))
        if kit is None:
            raise LookupError("There are no files to post")
        return FileResponse(kit.video, media_type="video/mp4", filename=kit.video.name)

    @app.post("/videos/{video}/kit/posted")
    def posted(
        video: int,
        link: Annotated[str, Form()] = "",
        undo: Annotated[bool, Form()] = False,
    ) -> Response:
        """The owner posted the video by hand, or says that they did not after all."""
        with open_store() as store:
            project = store.project(video)
            if store.step(video, publish_kit.APPROVAL).state != "done":
                raise NotAllowed("Approve this video first")
        try:
            if undo:
                publish_kit.unmark_posted(_kit_folder(video), project)
            else:
                publish_kit.mark_posted(_kit_folder(video), project, link)
        except (publish_kit.KitError, OSError) as error:
            raise NotAllowed(str(error)) from error
        return to_video(video)

    def _kit_folder(video: int) -> Path:
        return publish_kit.folder_of(database.parent, video)

    def _refuse_a_second_upload(store: Store, video: int) -> None:
        kit = publish_kit.read(_kit_folder(video), store.project(video))
        if kit and (kit.posted or kit.problem):
            raise NotAllowed(kit.problem or "You already posted this video on YouTube")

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

    @app.get("/videos/{video}/texts/{number}/{name}")
    def text_picture(video: int, number: int, name: str) -> Response:
        """The texts over a shot. The address names the shot, and the app knows the file."""
        with open_store() as store:
            attempts = store.attempts(video, "texts")
        output = attempts[number - 1].output if 1 <= number <= len(attempts) else None
        path = ((output or {}).get("pictures") or {}).get(name)
        if path is None or not Path(path).is_file():
            raise LookupError("There is no such picture")
        return FileResponse(path, media_type="image/png")

    @app.get("/videos/{video}/final_approval/{number}/part/{name}")
    def part(video: int, number: int, name: str) -> Response:
        """The picture of a 3D part. The address names the part, and the app knows the file."""
        with open_store() as store:
            attempts = store.attempts(video, "final_approval")
        output = attempts[number - 1].output if 1 <= number <= len(attempts) else None
        kept = ((output or {}).get("kept") or {}).get("parts", [])
        folder = next((Path(item["folder"]) for item in kept if item["id"] == name), None)
        if folder is None or not (folder / parts.PICTURE).is_file():
            raise LookupError("There is no such picture")
        return FileResponse(folder / parts.PICTURE, media_type="image/png")

    def _keep_what_is_approved(store: Store, video: int, attempt: int) -> None:
        """Saves the files to post, the 3D parts and the design of the texts of this video."""
        shown = store.attempt_to_approve(video, "final_approval")
        waits = store.step(video, "final_approval").state == "needs_approval"
        if shown is None or shown.id != attempt or not waits:
            return  # an old page, which the store refuses
        try:
            name = store.project(video).concept
            parts.install((shown.output or {}).get("kept"), concepts.get(name))
            series.keep(database.parent, name, video, shown.output or {})
        except OSError as error:
            raise NotAllowed(
                f"The 3D parts or the texts could not be saved, so try again: {error}"
            ) from error
        if demo:
            return  # its video is a pretend one
        try:
            real = "fact_check" in {step.name for step in store.steps(video)}
            publish_kit.make(_kit_folder(video), store.project(video), shown.output, real)
        except publish_kit.KitError as error:
            raise NotAllowed(f"The files to post could not be saved. {error}") from error

    @app.post("/videos/{video}/storyboard/ask")
    def ask_for_changes(video: int, form: Annotated[dict[str, str], Depends(_form)]) -> Response:
        """The owner says in words what should change, and Claude plans the shots again."""
        attempt = form.get("attempt", "")
        with open_store() as store:
            boards = store.attempts(video, "storyboard")
            shown = next((a for a in boards if str(a.id) == attempt and a.output), None)
            if shown is None:
                raise NotAllowed("This is not the latest version. Reload the page and look again")
            wishes = []
            for number, shot in enumerate(shown.output["plan"]["shots"], 1):
                if wish := " ".join(form.get(f"note.{shot['name']}", "").split()):
                    wishes.append(f"Shot {number}: {wish[:LONGEST_WISH]}")
            if wish := " ".join(form.get("note", "").split()):
                wishes.append(f"Whole video: {wish[:2000]}")
            if not wishes:
                raise NotAllowed("Say what Claude should change, for a shot or the whole video")
            again = REDONE_BY["storyboard"][0]
            store.reject(video, "storyboard", shown.id, "\n".join(wishes), again)
            store.retry(video, again)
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
        path = _middle_picture(shots[shot - 1])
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
            title = adopts = None
            if step == CONCEPT:
                shown = store.attempt_to_approve(video, step)
                adopts = _new_concept(shown, attempt, home.concepts, home.universes)
            if step == "idea":
                title = _chosen_title(store.attempt_to_approve(video, step), choice)
            if step == "final_approval":
                _keep_what_is_approved(store, video, attempt)
            if step == PUBLISH:
                _refuse_a_second_upload(store, video)
            store.approve(
                video, step, attempt, note.strip(), choice=choice, new_title=title, adopts=adopts
            )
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
            if redo and redo not in {one.name for one in store.steps(video)}:
                raise NotAllowed("This video was started before this step existed")
            store.reject(video, step, attempt, note.strip(), redo or None)
            store.retry(video, redo or step)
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

    @app.post("/videos/{video}/style")
    def use_the_new_style(video: int, version: Annotated[int, Form()]) -> Response:
        """The owner wants the current style of the universe in a video that has another one."""
        with open_store() as store:
            style = _new_style(store, store.project(video), concepts)
            if style is None or style.version != version:
                raise NotAllowed("This style is not the current one any more. Reload the page")
            store.restyle(video, {STYLE_VERSION: version})
        return to_video(video)

    @app.post("/videos/{video}/{step}/retry")
    def retry(video: int, step: str) -> Response:
        with open_store() as store:
            store.retry(video, step)
        return to_video(video)

    @app.post("/videos")
    def add_video(concept: Annotated[str, Form()], theme: Annotated[str, Form()] = "") -> Response:
        theme = " ".join(theme.split())
        if concept == NEW_CONCEPT:
            return propose_concept(theme)
        if concept not in concepts:
            raise NotAllowed("This concept does not exist")
        if not theme or len(theme) > LONGEST_THEME:
            raise NotAllowed(f"Type a theme of 1 to {LONGEST_THEME} characters")
        title = _short_title(theme)
        steps = concepts[concept].steps
        with open_store() as store:
            if concepts[concept].universe is not None:
                steps = tuple(step for step in steps if step != UNIVERSE)
            elif UNIVERSE in steps and (first := store.undecided(concept, UNIVERSE)):
                raise NotAllowed(
                    f"Approve the universe in the video “{first.title}” first. All the videos of"
                    " this concept share it"
                )
            video = store.create_project(concept, title, steps, theme=theme)
        return to_video(video)

    def propose_concept(wish: str) -> Response:
        """A video that starts by creating its own concept. Without a wish, Claude chooses."""
        if len(wish) > LONGEST_THEME:
            raise NotAllowed(f"Describe the new series in at most {LONGEST_THEME} characters")
        title = f"New concept: {_short_title(wish)}" if wish else "New concept"
        with open_store() as store:
            if first := store.undecided("", CONCEPT):
                raise NotAllowed(f"Decide about the concept in “{first.title}” first")
            video = store.create_project("", title, [CONCEPT], theme=wish)
        return to_video(video)

    @app.get("/universes")
    def universes(request: Request) -> Response:
        with open_store() as store:
            projects = reversed(store.projects())
            views = [_view(store, project, built, database.parent) for project in projects]
            found = _universes([*concepts.values()], views, store, database.parent)
        return page(request, "universes.html", universes=found, chat_address="/universes/chat")

    @app.get("/universes/chat")
    def conversation_about_looks(
        at: str = "", seen: str = "", after: int | None = None
    ) -> dict[str, Any]:
        """The same as for a video, for the requests of all universes. `at` is such as "3"."""
        with open_store() as store:
            asked = store.look_requests()[::-1]
        names = {one.id: one.name for c in [*concepts.values()] if (one := c.universe)}
        talks = [
            Talk(
                str(one.id),
                f"{names.get(one.universe, one.universe)}, looks {one.id}",
                looks_folder(database.parent, one.universe, one.id),
                one.state == "running",
            )
            for one in asked
        ]
        return _conversation(talks, at, seen, after)

    @app.post("/universes/{universe}/looks")
    async def improve_the_look(request: Request, universe: str) -> Response:
        """Claude makes three looks. The owner may say what they want, and add examples."""
        if demo:
            raise NotAllowed("The demo has no real scenes to show new looks on")
        wish, given, links = await _words_and_examples(request, "wish")
        if len(wish) > LONGEST_LOOK_WISH:
            raise NotAllowed(f"Describe the look in at most {LONGEST_LOOK_WISH} characters")
        names = [c.id for c in [*concepts.values()] if c.universe and c.universe.id == universe]
        if not names:
            raise LookupError("There is no such universe")
        with open_store() as store:
            projects = reversed(store.projects())
            views = [VideoView(project, []) for project in projects]
            video = _video_for_looks(store, views, names)
            if not video:
                raise NotAllowed("Make the storyboard of a first video, so that looks can be shown")
            seen = [
                f"{look['name']}: {look['look']}"
                for one in store.look_requests(universe)
                for look in (one.output or {}).get("looks", [])
                if look["key"] != looks.CURRENT
            ]
            saved = looks.save_examples(database.parent, universe, given)
            new = {"wish": wish, "seen": seen, "links": links, **saved}
            store.ask_for_looks(universe, video, new)
        return to_universe(universe)

    @app.post("/universes/{universe}/looks/{number}/{look}/change")
    async def change_a_look(request: Request, universe: str, number: int, look: str) -> Response:
        """The owner says what should be different in one of the looks, also with examples."""
        note, given, links = await _words_and_examples(request, "note")
        if not note or len(note) > LONGEST_LOOK_WISH:
            raise NotAllowed(f"Say what should change, in 1 to {LONGEST_LOOK_WISH} characters")
        with open_store() as store:
            asked = _asked(store, universe, number)
            change = {
                "request": number,
                "look": look,
                "name": _shown_look(asked, look)["name"],
                "words": _shown_look(asked, look)["look"],
                "note": note,
                "stage": asked.output.get("stage", looks.DEVELOPED),
                "examples": bool(given or links),
            }
            saved = looks.save_examples(database.parent, universe, given)
            kept = saved | {"links": links} if given or links else _examples_of(asked)
            new = {"wish": note, "change": change, **kept}
            store.ask_for_looks(universe, asked.project_id, new)
        return to_universe(universe)

    @app.post("/universes/{universe}/looks/{number}/{look}/develop")
    def develop_a_look(universe: str, number: int, look: str) -> Response:
        """The owner picked a look from its first picture: Claude makes it ready to use."""
        with open_store() as store:
            asked = _asked(store, universe, number)
            if look == looks.CURRENT or asked.output.get("stage") != looks.PICTURE:
                raise NotAllowed("This look is already developed")
            _go_on(store, asked, look, "develop")
        return to_universe(universe)

    @app.post("/universes/{universe}/looks/{number}/{look}/move")
    def show_ways_to_move(universe: str, number: int, look: str) -> Response:
        """Claude makes three clips of the look, each with another movement."""
        with open_store() as store:
            asked = _asked(store, universe, number)
            shown = _shown_look(asked, look)
            if look == looks.CURRENT or asked.output.get("stage") == looks.PICTURE:
                raise NotAllowed("Develop this look first, so that its scenes can move")
            if not shown.get("clip"):
                raise NotAllowed("This look has no clip yet, so its movement cannot be compared")
            _go_on(store, asked, look, "move")
        return to_universe(universe)

    def _go_on(store: Store, asked: LookRequest, look: str, what: str) -> None:
        """A new request for one look of an earlier one."""
        shown = _shown_look(asked, look)
        change = {"request": asked.id, "look": look, what: True, "name": shown["name"]}
        change |= {"words": shown["look"], "why": shown["why"]}
        new = {"wish": asked.request.get("wish", ""), "change": change, **_examples_of(asked)}
        store.ask_for_looks(asked.universe, asked.project_id, new)

    async def _words_and_examples(request: Request, field: str) -> tuple[str, list[str], list[str]]:
        form = await request.form()
        words = " ".join(str(form.get(field, "")).split())
        given = [str(text) for text in form.getlist("example") if text]
        return words, given, look_web.read_links(str(form.get("links", "")))

    def _examples_of(asked: LookRequest) -> dict[str, Any]:
        """The bar stays the same while a look goes on."""
        kept = (asked.output or {}).get("bar") or asked.request  # also the pictures of the links
        return {
            name: kept.get(name, empty) for name, empty in (("examples", []), ("examples_in", ""))
        }

    @app.post("/universes/{universe}/looks/{number}/{look}/use")
    def use_a_look(universe: str, number: int, look: str) -> Response:
        """The look becomes the style of new videos. The earlier versions stay."""
        with open_store() as store:
            shown = _shown_look(_asked(store, universe, number), look)
        if look not in looks.LOOKS_TO_USE or not shown.get("clip"):
            raise NotAllowed("This look cannot be used, because it has no clip that you could see")
        looks.use(looks_folder(database.parent, universe, number), look, _folder_of(universe))
        return _style_changed(universe)

    @app.post("/universes/{universe}/style")
    def use_an_earlier_style(universe: str, version: Annotated[int, Form()]) -> Response:
        folder = _folder_of(universe)
        if version not in styles.versions(folder):
            raise NotAllowed("This version does not exist")
        styles.choose(folder, version)
        return _style_changed(universe)

    def _folder_of(universe: str) -> Path:
        mine = [c.universe for c in [*concepts.values()] if c.universe]
        found = next((one.folder for one in mine if one.id == universe), None)
        if found is None:
            raise LookupError("There is no such universe")
        return found

    def _style_changed(universe: str) -> Response:
        """The worker and the pages see the new style at once."""
        for concept in [*concepts.values()]:
            if concept.universe and concept.universe.id == universe:
                concepts[concept.id] = load_concept(concept.folder, home.universes)
        return to_universe(universe)

    def _shown_look(asked: LookRequest, key: str) -> dict[str, Any]:
        shown = (asked.output or {}).get("looks", [])
        look = next((one for one in shown if one["key"] == key), None)
        if look is None:
            raise LookupError("There is no such look")
        return look

    @app.post("/universes/{universe}/looks/{number}/retry")
    def go_on_with_looks(universe: str, number: int) -> Response:
        with open_store() as store:
            _asked(store, universe, number)
            store.retry_looks(number)
        return to_universe(universe)

    @app.get("/universes/{universe}/looks/{number}/{look}/{shot}")
    def look_picture(universe: str, number: int, look: str, shot: str) -> Response:
        """A scene in a look. The address only gives names that the app knows."""
        with open_store() as store:
            made = _asked(store, universe, number).output or {}
        if look not in [one["key"] for one in made.get("looks", [])] or shot not in [
            *made["shots"],
            "clip",
        ]:
            raise LookupError("There is no such picture")
        folder = looks_folder(database.parent, universe, number)
        path = folder / looks.PICTURES / look / (looks.CLIP if shot == "clip" else f"{shot}.png")
        if not path.is_file():
            raise LookupError("The picture was deleted")
        return FileResponse(path, media_type="video/mp4" if shot == "clip" else "image/png")

    def _asked(store: Store, universe: str, number: int) -> LookRequest:
        asked = store.look_request(number)
        if asked.universe != universe:
            raise LookupError("This request is for another universe")
        return asked

    def to_universe(universe: str) -> RedirectResponse:
        return RedirectResponse(f"/universes#universe-{universe}", 303)

    @app.get("/usage")
    def usage_of_claude(request: Request) -> Response:
        names = {concept.id: concept.name for concept in concepts.values()}
        with open_store() as store:
            shown = usage_page.build(
                store.claude_talks(),
                request.query_params,
                names,
                store.finished_videos(),
                store.seconds_of,
                datetime.now().astimezone().date(),
            )
        return page(request, "usage.html", usage=shown)

    @app.get("/lessons")
    def lessons(request: Request) -> Response:
        with open_store() as store:
            learned, waiting = store.lessons(), len(store.notes_to_learn())
        # A concept that is missing or has a mistake still shows its lessons.
        names = {lesson.concept: lesson.concept for lesson in learned}
        names |= {concept.id: concept.name for concept in [*concepts.values()]}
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

    @app.get("/settings")
    def settings(request: Request, folder: str = "") -> Response:
        """`folder` is what the owner picked in the window. Nothing changes until they send it."""
        choice = folders.read()
        return page(
            request,
            "settings.html",
            folder=home.data,
            free=shutil.disk_usage(home.data).free,
            waiting=choice.move_to,
            picked=folder,
        )

    @app.post("/settings/choose")
    def choose_folder() -> Response:
        _not_in_the_demo()
        if not window.acquire(blocking=False):
            raise NotAllowed("The folder window is already open, maybe behind the browser")
        try:
            chosen = folders.choose_in_a_window(str(folders.nearest(home.data.parent)))
        finally:
            window.release()
        return RedirectResponse(f"/settings?{urlencode({'folder': chosen})}", 303)

    @app.post("/settings/folder")
    def move_folder(folder: Annotated[str, Form()] = "") -> Response:
        _not_in_the_demo()
        folders.ask_for_move(folder)
        return RedirectResponse("/settings", 303)

    @app.post("/settings/cancel")
    def cancel_move() -> Response:
        _not_in_the_demo()
        folders.cancel_move()
        return RedirectResponse("/settings", 303)

    def _not_in_the_demo() -> None:
        if demo:
            raise NotAllowed("The demo deletes its files at the end, so it has no folder to move")

    return OnlyFromDashboard(app, address)
