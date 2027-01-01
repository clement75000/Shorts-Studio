"""Runs the steps one at a time, and saves what happened."""

import logging
import secrets
import sqlite3
import threading
import traceback
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from shorts_studio import chat, usage
from shorts_studio.lessons import LESSONS, learn
from shorts_studio.modules import Modules, NothingUploaded, Paused, PlanLimit
from shorts_studio.steps import PUBLISH, STEP_BY_NAME, attempt_folder
from shorts_studio.store import Project, Store

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Job:
    """Everything that a step needs to do its work."""

    project: Project
    step: str
    input: dict[str, Any]
    results: Mapping[str, Any]  # what each earlier step made
    choices: Mapping[str, int]  # which item the owner chose, for steps that offer several
    confirmed_by_owner: Mapping[int, str]  # facts checked by hand, with the owner's notes
    history: list[Any]  # what this step made before, oldest first
    other_titles: list[str]  # the stories of the other videos
    lessons: list[str]  # what the owner's notes on other videos taught for this step
    feedback: str | None  # why the owner refused the previous result, if they did
    folder: Path  # for this attempt's files only
    modules: Modules


@dataclass(frozen=True)
class Corrected:
    """The result of a step that also corrected earlier ones."""

    output: Any
    earlier: Mapping[str, Any]  # by step


# Does the work of one step. What it returns is saved as JSON, so files are given as text paths.
StepFunction = Callable[[Job], Any]


LOOKS = "looks"
# The storyboard corrects the shot list, and the final approval keeps parts of the 3D work.
LESSONS_FROM = {"storyboard": "shot_list", "final_approval": "preview"}


def looks_folder(data: Path, universe: str, request: int) -> Path:
    """As deep as the folder of an attempt, so that the work finds the owner's folder alike."""
    return data / LOOKS / universe / "requests" / str(request)


class Worker:
    def __init__(
        self,
        store: Store,
        functions: Mapping[str, StepFunction],
        modules: Modules,
        data: Path,
        learns: bool = False,
        looks: StepFunction | None = None,
    ):
        """`learns` lets Claude turn the owner's notes into lessons for later videos. `looks` makes
        the new looks that the owner asks for on the Universes page."""
        self._store = store
        self._functions = functions
        self._modules = modules
        self._data = data
        self._learns = learns
        self._looks = looks
        self._paused: dict[str, datetime] = {}  # steps that wait for the Claude plan

    def run_next(self) -> bool:
        """Runs the next step that is ready. Returns False if there is nothing to do."""
        chat.save_in(None)  # what Claude says between two steps belongs to neither
        now = datetime.now(UTC)
        self._paused = {step: until for step, until in self._paused.items() if until > now}
        self._learn()
        if self._make_looks():
            return True
        # A step that is not built yet simply waits for a newer version of the app.
        not_built = STEP_BY_NAME.keys() - self._functions.keys()
        ready = self._store.next_job(skip=not_built | self._paused.keys())
        if ready is None:
            return False
        project_id, step = ready
        used = self._store.latest_results(project_id, before=step)
        input = {"uses_attempts": {name: attempt.id for name, attempt in used.items()}}
        by_hand = self._store.facts_by_hand(project_id)
        if by_hand and step != "fact_check":
            input["facts_confirmed_by_owner"] = by_hand
        project = self._store.project(project_id)
        taught = LESSONS_FROM.get(step, step)
        lessons = [lesson.text for lesson in self._store.lessons(project.concept, taught)]
        if lessons:
            input["lessons"] = lessons
        if step == PUBLISH:
            # Saved before the upload, so that an interrupted upload can be found on the channel.
            input["code"] = f"SS-{secrets.token_hex(4)}"
        feedback = self._store.feedback(project_id, step)
        earlier = self._store.attempts(project_id, step)
        attempt_id = self._store.start(project_id, step, input)
        number = len(earlier) + 1
        folder = attempt_folder(self._data / "videos" / str(project_id), step, number)
        log.info("Video %s: %s, attempt %s", project_id, step, number)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            chat.save_in(folder)
            results = {name: attempt.output for name, attempt in used.items()}
            job = Job(
                project=project,
                step=step,
                input=input,
                results=results,
                choices=self._store.choices(project_id),
                confirmed_by_owner=by_hand,
                history=[a.output for a in earlier if a.output is not None],
                other_titles=self._store.chosen_titles(except_project=project_id),
                lessons=lessons,
                feedback=feedback,
                folder=folder,
                modules=self._modules,
            )
            with usage.recorded(self._store.claude_use(project_id, step, attempt_id)):
                made = self._functions[step](job)
            if not isinstance(made, Corrected):
                made = Corrected(made, {})
            self._store.finish(attempt_id, made.output, made.earlier)
        except Paused as pause:
            self._store.postpone(attempt_id, str(pause))
        except PlanLimit as limit:
            # Other steps can go on: rendering, for example, does not need Claude.
            if step == PUBLISH:
                self._record_error(attempt_id, step, folder, limit)
            else:
                self._wait(step, limit)
                self._store.postpone(attempt_id, str(limit))
                log.warning("%s waits: %s", step, limit)
        except Exception as error:
            self._record_error(attempt_id, step, folder, error)
        return True

    def _make_looks(self) -> bool:
        """The owner looks at the page and waits for this, so it comes before the next step."""
        if self._looks is None or LOOKS in self._paused:
            return False
        asked = self._store.next_look_request()
        if asked is None:
            return False
        project = self._store.project(asked.project_id)
        folder = looks_folder(self._data, asked.universe, asked.id)
        self._store.start_looks(asked.id)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            chat.save_in(folder)
            job = Job(
                project=project,
                step=LOOKS,
                input=asked.request,
                results=self._store.made(project.id),
                choices={},
                confirmed_by_owner={},
                history=[],
                other_titles=[],
                lessons=[one.text for one in self._store.lessons(project.concept, "preview")],
                feedback=None,
                folder=folder,
                modules=self._modules,
            )
            save = self._store.claude_use(project.id, LOOKS, look_request_id=asked.id)
            with usage.recorded(save):
                made = self._looks(job)
            self._store.finish_looks(asked.id, made)
        except Paused as pause:
            self._store.postpone_looks(asked.id, str(pause))
        except PlanLimit as limit:
            self._wait(LOOKS, limit)
            self._store.postpone_looks(asked.id, str(limit))
        except Exception as error:
            self._store.fail_looks(asked.id, str(error) or type(error).__name__)
            self._save_error(folder)
            log.warning("The new looks stopped: %s", error)
        return True

    def _learn(self) -> None:
        """Reads the owner's new notes. If that fails, the videos go on, and it tries later."""
        if not self._learns or LESSONS in self._paused:
            return
        try:
            learn(self._store, self._modules.claude)
        except PlanLimit as limit:
            self._wait(LESSONS, limit)
            log.warning("Lessons wait: %s", limit)
        except Exception as error:
            self._paused[LESSONS] = datetime.now(UTC) + timedelta(minutes=30)
            log.warning("Lessons wait 30 minutes: %s", error)

    def _wait(self, step: str, limit: PlanLimit) -> None:
        self._paused[step] = limit.until
        try:
            self._store.add_wait(step, str(limit), limit.until)
        except sqlite3.Error as error:  # only information for the owner
            log.warning("The wait could not be noted: %s", error)

    def _record_error(self, attempt_id: int, step: str, folder: Path, error: Exception) -> None:
        message = str(error) or type(error).__name__
        nothing_happened = isinstance(error, NothingUploaded | NotImplementedError)
        if step == PUBLISH and not nothing_happened:
            # Anything unexpected may have happened after the upload, so never assume it failed.
            self._store.lose_track(attempt_id, message)
        else:
            self._store.fail(attempt_id, message)
        log.warning("%s stopped: %s", step, message)
        self._save_error(folder)

    @staticmethod
    def _save_error(folder: Path) -> None:
        try:
            (folder / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        except OSError:
            log.warning("The details of the error could not be saved in %s", folder)

    def run(self, stop: threading.Event, pause: float = 1.0) -> None:
        """Works until `stop` is set. The step in progress is finished first."""
        self._store.recover()
        while not stop.is_set():
            if not self.run_next():
                stop.wait(pause)


class AlreadyRunning(Exception):
    """Another copy of the app is already working on these videos."""


@contextmanager
def only_worker(data: Path) -> Iterator[None]:
    """Makes sure that one worker at a time uses the data folder.

    A second one would think that the first one's step was interrupted. The lock is held by
    SQLite, so it disappears even if the app crashes.
    """
    data.mkdir(parents=True, exist_ok=True)
    lock = sqlite3.connect(data / "worker.lock", timeout=0, autocommit=True)
    try:
        try:
            lock.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as error:
            raise AlreadyRunning("Shorts Studio is already running") from error
        yield
    finally:
        lock.close()
