"""Saves videos, their steps and every attempt, and enforces the rules for moving on.

The rules are in section 3 of the technical plan. Everything that changes a step goes through
this file, so the worker and the dashboard cannot skip an approval or publish twice.
"""

import json
import sqlite3
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import astuple, dataclass
from datetime import UTC, datetime
from typing import Any

from shorts_studio.database import transaction
from shorts_studio.steps import (
    CONCEPT,
    ONLY_THERE,
    PUBLISH,
    REDONE_BY,
    STEP_BY_NAME,
    Approval,
    check_steps,
)
from shorts_studio.usage import Conversation, ModelUse

SHOTS = "shot_list"


class NotAllowed(Exception):
    """The rules do not allow this action now. The message says why, in plain words."""


@dataclass(frozen=True)
class Project:
    id: int
    concept: str  # empty while Claude proposes a new one
    title: str
    language: str
    created_at: str
    theme: str


@dataclass(frozen=True)
class StepStatus:
    name: str
    state: str
    out_of_date: bool

    @property
    def finished(self) -> bool:
        return self.state == "done" and not self.out_of_date


@dataclass(frozen=True)
class Attempt:
    id: int
    project_id: int
    step: str
    number: int
    state: str
    input: Any
    output: Any
    error: str | None
    started_at: str
    finished_at: str | None


@dataclass(frozen=True)
class Note:
    """What the owner wrote when they approved or refused a result."""

    approval_id: int
    project_id: int
    concept: str
    title: str
    step: str
    approved: bool
    text: str


@dataclass(frozen=True)
class LookRequest:
    """The owner asked for new looks of a universe. It belongs to no video."""

    id: int
    universe: str
    project_id: int  # the video whose scenes the looks show
    request: Any
    state: str  # waiting, running, done or failed
    output: Any
    error: str | None  # also why it waits
    created_at: str


@dataclass(frozen=True)
class ClaudeTalk:
    """A conversation with Claude, and the work that it was for."""

    id: int
    project_id: int  # for new looks and lessons, the video whose scenes or note were used
    title: str
    concept: str
    step: str  # also "looks" or "lessons", which belong to no video
    attempt_id: int | None
    number: int | None  # of the attempt
    talk: Conversation


@dataclass(frozen=True)
class NewConcept:
    """What a video becomes when the owner approves the concept that it proposed."""

    id: str
    title: str
    theme: str
    steps: Sequence[str]  # what is left to do for the first video


@dataclass(frozen=True)
class Lesson:
    """Something to do better in later videos of a concept."""

    id: int
    concept: str
    step: str
    text: str
    note: str | None  # the owner's note that it comes from, if any
    title: str | None  # the video of that note
    by_director: bool = False  # the art director's own, from a preview that the owner approved


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class Store:
    def __init__(self, connection: sqlite3.Connection):
        self._db = connection

    # --- Reading ---

    def projects(self) -> list[Project]:
        """Every video, oldest first."""
        return [Project(**row) for row in self._db.execute("SELECT * FROM projects ORDER BY id")]

    def project(self, project_id: int) -> Project:
        row = self._db.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if row is None:
            raise LookupError(f"There is no video {project_id}")
        return Project(**row)

    def steps(self, project_id: int) -> list[StepStatus]:
        rows = self._db.execute(
            "SELECT name, state, out_of_date FROM steps WHERE project_id = ? ORDER BY position",
            (project_id,),
        ).fetchall()
        if not rows:
            raise LookupError(f"There is no video {project_id}")
        return [StepStatus(row["name"], row["state"], bool(row["out_of_date"])) for row in rows]

    def step(self, project_id: int, name: str) -> StepStatus:
        for status in self.steps(project_id):
            if status.name == name:
                return status
        raise LookupError(f"Video {project_id} has no step {name}")

    def current_step(self, project_id: int) -> StepStatus | None:
        """The first step that is not finished, or None if they all are."""
        return next((s for s in self.steps(project_id) if not s.finished), None)

    def attempts(self, project_id: int, step: str) -> list[Attempt]:
        """Every attempt of a step, oldest first."""
        rows = self._db.execute(
            "SELECT * FROM attempts WHERE project_id = ? AND step = ? ORDER BY number",
            (project_id, step),
        )
        return [self._attempt(row) for row in rows]

    def latest_results(self, project_id: int, before: str) -> dict[str, Attempt]:
        """The attempt that each step before this one ended with."""
        names = [status.name for status in self.steps(project_id)]
        earlier = names[: names.index(before)]
        return {name: self.attempts(project_id, name)[-1] for name in earlier}

    def made(self, project_id: int) -> dict[str, Any]:
        """The last result of each step, also of one that will run again. The oldest first."""
        tries = [a for step in self.steps(project_id) for a in self.attempts(project_id, step.name)]
        last = {a.step: a for a in tries if a.output is not None}
        return {a.step: a.output for a in sorted(last.values(), key=lambda a: a.id)}

    def last_refusal(self, project_id: int, step: str) -> str | None:
        """The owner's note, if they refused the latest result of this step."""
        row = self._db.execute(
            "SELECT approved, note FROM approvals WHERE attempt_id = ("
            " SELECT max(id) FROM attempts WHERE project_id = ? AND step = ?"
            ") AND step = ? ORDER BY id DESC LIMIT 1",
            (project_id, step, step),
        ).fetchone()
        return row["note"] if row and not row["approved"] else None

    def feedback(self, project_id: int, step: str) -> str | None:
        """What the owner wants changed when this step runs again, from their latest refusal.

        It counts until there is a new result: a try that failed or had to wait keeps the note.
        """
        sources = [name for name, steps in REDONE_BY.items() if step in steps] or [step]
        found = []
        for source in sources:
            row = self._db.execute(
                "SELECT id, approved, note, redo FROM approvals WHERE attempt_id = ("
                " SELECT max(id) FROM attempts WHERE project_id = ? AND step = ? AND state = 'done'"
                ") AND step = ? ORDER BY id DESC LIMIT 1",
                (project_id, source, source),
            ).fetchone()
            # A new plan changes the 3D work too, so the preview also hears that note. A note for
            # the texts, the sound or the voices is only for them, not for the 3D work.
            goes_to = row["redo"] if row else None
            also_mine = source == step and goes_to not in ONLY_THERE
            is_mine = row and (goes_to in (None, step) or also_mine)
            if is_mine and not row["approved"]:
                found.append((row["id"], row["note"]))
        return max(found)[1] if found else None

    def choices(self, project_id: int) -> dict[str, int]:
        """What the owner chose in the latest result of each step that offers several."""
        rows = self._db.execute(
            "SELECT p.step, p.choice FROM approvals p WHERE p.project_id = ? AND p.approved"
            " AND p.choice IS NOT NULL AND p.attempt_id = ("
            " SELECT max(id) FROM attempts a WHERE a.project_id = p.project_id AND a.step = p.step"
            ") ORDER BY p.id",
            (project_id,),
        )
        return {row["step"]: row["choice"] for row in rows}

    def facts_by_hand(self, project_id: int) -> dict[int, str]:
        """The claims of the latest fact check that the owner confirmed, with their notes."""
        rows = self._db.execute(
            "SELECT claim, note FROM checks_by_hand WHERE attempt_id = ("
            " SELECT max(id) FROM attempts WHERE project_id = ? AND step = 'fact_check'"
            ") ORDER BY claim",
            (project_id,),
        )
        return {row["claim"]: row["note"] for row in rows}

    def chosen_titles(self, except_project: int) -> list[str]:
        """The titles of the other videos whose story was chosen."""
        rows = self._db.execute(
            "SELECT title FROM projects WHERE id != ? AND id IN ("
            " SELECT project_id FROM approvals WHERE step = 'idea' AND approved"
            ") ORDER BY id",
            (except_project,),
        )
        return [row["title"] for row in rows]

    def undecided(self, concept: str, step: str) -> Project | None:
        """The first video of a concept that still has to make this step, or to get it approved."""
        for project in self.projects():
            if project.concept == concept and any(
                status.name == step and not status.finished for status in self.steps(project.id)
            ):
                return project
        return None

    def next_job(self, skip: Collection[str] = ()) -> tuple[int, str] | None:
        """The next step that can run without the owner, from the oldest video first.

        Steps in `skip` are left for later.
        A step that failed or was refused is left alone until the owner asks for a retry.
        """
        for project in self.projects():
            step = self.current_step(project.id)
            if step and step.name not in skip and (step.state == "waiting" or step.out_of_date):
                try:
                    self._check_can_start(project.id, step.name)
                except NotAllowed:
                    continue
                return project.id, step.name
        return None

    # --- Working ---

    def create_project(
        self, concept: str, title: str, steps: Sequence[str], theme: str = "", language: str = "en"
    ) -> int:
        check_steps(steps)
        with transaction(self._db):
            project_id = self._db.execute(
                "INSERT INTO projects (concept, title, theme, language, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (concept, title, theme, language, _now()),
            ).lastrowid
            self._db.executemany(
                "INSERT INTO steps (project_id, name, position) VALUES (?, ?, ?)",
                [(project_id, name, position) for position, name in enumerate(steps)],
            )
        return project_id

    def start(self, project_id: int, step: str, input: Any = None) -> int:
        """Starts a first attempt or a retry, and returns the attempt's number in the database.

        The later steps become out of date. Their attempts are kept.
        """
        data = json.dumps(input)
        with transaction(self._db):
            self._check_can_start(project_id, step)
            number = len(self.attempts(project_id, step)) + 1
            attempt_id = self._db.execute(
                "INSERT INTO attempts (project_id, step, number, input, started_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (project_id, step, number, data, _now()),
            ).lastrowid
            self._set_step(project_id, step, "running")
            self._outdate_later_steps(project_id, step)
        return attempt_id

    def retry(self, project_id: int, step: str) -> None:
        """The owner asks to run a step again. The worker starts it when it can."""
        with transaction(self._db):
            self._check_can_retry(project_id, step)
            self._set_step(project_id, step, "waiting")
            self._outdate_later_steps(project_id, step)

    def restyle(self, project_id: int, mark: Mapping[str, Any]) -> None:
        """The owner wants the video in another style. The shots stay, and are drawn again.

        `mark` is what the shot list notes about its style.
        """
        with transaction(self._db):
            self._check_can_retry(project_id, SHOTS)
            # Shots that are out of date must be planned again first, for the new script.
            if not self.step(project_id, SHOTS).finished:
                raise NotAllowed("Wait until the shots of this video are planned")
            last = self.attempts(project_id, SHOTS)[-1]
            self._add_result(last, json.dumps({**last.output, **mark}), {"restyled": True})
            self._set_step(project_id, SHOTS, "done")
            self._outdate_later_steps(project_id, SHOTS)

    def add_step(self, project_id: int, step: str) -> bool:
        """Gives a video a step that is newer than it. Returns False if it is too late.

        It is too late when the owner approved a result that comes after this step.
        """
        with transaction(self._db):
            steps = {status.name: status for status in self.steps(project_id)}
            names = [one.name for one in STEP_BY_NAME.values() if one.name in {*steps, step}]
            later = names[names.index(step) + 1 :]
            decided = any(steps[name].state in ("done", "running", "unknown") for name in later)
            if step in steps or decided:
                return False
            # From the last one, because two steps never share a position.
            at = names.index(step)
            for name in reversed(later):
                self._db.execute(
                    "UPDATE steps SET position = position + 1 WHERE project_id = ? AND name = ?",
                    (project_id, name),
                )
            self._db.execute(
                "INSERT INTO steps (project_id, name, position) VALUES (?, ?, ?)",
                (project_id, step, at),
            )
            self._outdate_later_steps(project_id, step)
        return True

    def can_retry(self, project_id: int, step: str) -> bool:
        try:
            self._check_can_retry(project_id, step)
        except NotAllowed:
            return False
        return True

    def finish(
        self, attempt_id: int, output: Any = None, corrected: Mapping[str, Any] | None = None
    ) -> None:
        """Saves the result. The step is done, or waits for the owner's approval.

        `corrected` holds new results of earlier steps, if this step found mistakes in them. Each
        one becomes a new attempt of its own step, so that everything after it uses it.
        """
        data = json.dumps(output)
        with transaction(self._db):
            attempt = self._running(attempt_id)
            for step, result in (corrected or {}).items():
                self._correct(attempt, step, json.dumps(result))
            self._close(attempt, "done", output=data)
            if STEP_BY_NAME[attempt.step].approval is Approval.AFTER:
                self._set_step(attempt.project_id, attempt.step, "needs_approval")
            else:
                self._step_done(attempt.project_id, attempt.step)

    def _correct(self, by: Attempt, step: str, data: str) -> None:
        names = [status.name for status in self.steps(by.project_id)]
        if names.index(step) >= names.index(by.step) or STEP_BY_NAME[step].approval is not (
            Approval.NONE
        ):
            raise NotAllowed(f"{by.step} may not correct {step}")
        last = self.attempts(by.project_id, step)[-1]
        self._add_result(last, data, {"corrected_during": by.step})

    def _add_result(self, last: Attempt, data: str, why: Mapping[str, Any]) -> None:
        """A finished attempt after the last one, made by something else than the step itself."""
        given = json.dumps((last.input or {}) | why)
        self._db.execute(
            "INSERT INTO attempts"
            " (project_id, step, number, state, input, output, started_at, finished_at)"
            " VALUES (?, ?, ?, 'done', ?, ?, ?, ?)",
            (last.project_id, last.step, last.number + 1, given, data, _now(), _now()),
        )

    def fail(self, attempt_id: int, error: str) -> None:
        """Records an error. For publishing, use it only if nothing can have been uploaded."""
        with transaction(self._db):
            self._stop(self._running(attempt_id), "failed", error)

    def postpone(self, attempt_id: int, reason: str) -> None:
        """Ends an attempt that must wait. The worker tries the step again later by itself."""
        with transaction(self._db):
            attempt = self._running(attempt_id)
            if attempt.step == PUBLISH:
                raise NotAllowed("Publishing is never tried again by itself")
            self._close(attempt, "failed", error=reason)
            self._set_step(attempt.project_id, attempt.step, "waiting")

    def lose_track(self, attempt_id: int, error: str) -> None:
        """Records an upload that was interrupted: the video may or may not be on YouTube."""
        with transaction(self._db):
            attempt = self._running(attempt_id)
            if attempt.step != PUBLISH:
                raise NotAllowed("Only publishing can have an unknown result")
            self._stop(attempt, "unknown", error)

    def recover(self) -> list[Attempt]:
        """Closes attempts that were running when the app stopped. Call it when the app starts."""
        with transaction(self._db):
            rows = self._db.execute("SELECT * FROM attempts WHERE state = 'running'").fetchall()
            stopped = [self._attempt(row) for row in rows]
            for attempt in stopped:
                state = "unknown" if attempt.step == PUBLISH else "failed"
                self._stop(attempt, state, "The app stopped during this step")
                if STEP_BY_NAME[attempt.step].goes_on:
                    self._set_step(attempt.project_id, attempt.step, "waiting")
            self._db.execute("UPDATE look_requests SET state = 'waiting' WHERE state = 'running'")
        return stopped

    # --- New looks for a universe ---

    def look_requests(self, universe: str | None = None) -> list[LookRequest]:
        """Oldest first."""
        rows = self._db.execute(
            "SELECT * FROM look_requests WHERE universe = coalesce(?, universe) ORDER BY id",
            (universe,),
        )
        return [self._look_request(row) for row in rows]

    def look_request(self, request_id: int) -> LookRequest:
        row = self._db.execute("SELECT * FROM look_requests WHERE id = ?", (request_id,)).fetchone()
        if row is None:
            raise LookupError(f"There is no request {request_id}")
        return self._look_request(row)

    def ask_for_looks(self, universe: str, project_id: int, request: Mapping[str, Any]) -> int:
        with transaction(self._db):
            if any(one.state in ("waiting", "running") for one in self.look_requests(universe)):
                raise NotAllowed("Claude is already making looks for this universe")
            return self._db.execute(
                "INSERT INTO look_requests (universe, project_id, request, created_at)"
                " VALUES (?, ?, ?, ?)",
                (universe, project_id, json.dumps(request), _now()),
            ).lastrowid

    def retry_looks(self, request_id: int) -> None:
        """Goes on with a request that failed. Its finished parts are kept."""
        with transaction(self._db):
            asked = self.look_request(request_id)
            if asked.state != "failed" or asked != self.look_requests(asked.universe)[-1]:
                raise NotAllowed("Only the newest request can go on, if it failed")
            self._set_look_request(request_id, "waiting")

    def next_look_request(self) -> LookRequest | None:
        return next((one for one in self.look_requests() if one.state == "waiting"), None)

    def start_looks(self, request_id: int) -> None:
        with transaction(self._db):
            if self.look_request(request_id).state != "waiting":
                raise NotAllowed("This request is not waiting")
            self._set_look_request(request_id, "running")

    def finish_looks(self, request_id: int, output: Any) -> None:
        self._stop_looks(request_id, "done", output=json.dumps(output))

    def fail_looks(self, request_id: int, error: str) -> None:
        self._stop_looks(request_id, "failed", error=error)

    def postpone_looks(self, request_id: int, reason: str) -> None:
        self._stop_looks(request_id, "waiting", error=reason)

    def _stop_looks(self, request_id: int, state: str, **values: str) -> None:
        with transaction(self._db):
            if self.look_request(request_id).state != "running":
                raise NotAllowed("This request is not running")
            self._set_look_request(request_id, state, **values)

    def _set_look_request(
        self, request_id: int, state: str, output: str | None = None, error: str | None = None
    ) -> None:
        self._db.execute(
            "UPDATE look_requests SET state = ?, output = ?, error = ? WHERE id = ?",
            (state, output, error, request_id),
        )

    @staticmethod
    def _look_request(row: sqlite3.Row) -> LookRequest:
        values = dict(row)
        values["request"] = json.loads(values["request"])
        values["output"] = None if values["output"] is None else json.loads(values["output"])
        return LookRequest(**values)

    def add_voice_use(self, service: str, voice: str, characters: int) -> None:
        with transaction(self._db):
            self._db.execute(
                "INSERT INTO voice_usage (month, service, voice, characters) VALUES (?, ?, ?, ?)"
                " ON CONFLICT DO UPDATE SET characters = characters + excluded.characters",
                (_now()[:7], service, voice, characters),
            )

    def voice_use(self) -> dict[str, int]:
        """The characters sent to each voice service this month."""
        rows = self._db.execute(
            "SELECT service, sum(characters) AS total FROM voice_usage WHERE month = ?"
            " GROUP BY service",
            (_now()[:7],),
        )
        return {row["service"]: row["total"] for row in rows}

    # --- What Claude uses ---

    def claude_use(
        self,
        project_id: int,
        step: str,
        attempt_id: int | None = None,
        look_request_id: int | None = None,
    ) -> Callable[[Conversation], None]:
        """Saves each conversation with Claude that it gets, as part of this work."""

        def save(talk: Conversation) -> None:
            place = (project_id, attempt_id, look_request_id, step, talk.task, talk.started_at)
            how = (talk.seconds, talk.turns, talk.ended, talk.complete, talk.count)
            with transaction(self._db):
                talk_id = self._db.execute(
                    "INSERT INTO claude_talks (project_id, attempt_id, look_request_id, step, task,"
                    " started_at, seconds, turns, ended, complete, count)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (*place, *how),
                ).lastrowid
                self._db.executemany(
                    "INSERT INTO claude_models (talk_id, model, fresh, kept, again, written, value)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [(talk_id, *astuple(one)) for one in talk.models],
                )

        return save

    def has_claude_use(self, attempt_id: int | None, look_request_id: int | None) -> bool:
        found = self._db.execute(
            "SELECT 1 FROM claude_talks WHERE attempt_id = ? OR look_request_id = ?",
            (attempt_id, look_request_id),
        )
        return found.fetchone() is not None

    def claude_talks(self) -> list[ClaudeTalk]:
        """Every conversation, oldest first."""
        rows = self._db.execute(
            "SELECT t.*, p.title, p.concept, a.number FROM claude_talks t"
            " JOIN projects p ON p.id = t.project_id"
            " LEFT JOIN attempts a ON a.id = t.attempt_id ORDER BY t.started_at, t.id"
        ).fetchall()
        # Read after the conversations, so that none of them lacks its models.
        models: dict[int, list[ModelUse]] = {}
        for row in self._db.execute("SELECT * FROM claude_models ORDER BY talk_id, model"):
            values = dict(row)
            models.setdefault(values.pop("talk_id"), []).append(ModelUse(**values))
        about = ("id", "project_id", "title", "concept", "step", "attempt_id", "number")
        said = ("task", "started_at", "seconds", "turns", "ended", "count")
        return [
            ClaudeTalk(
                **{name: row[name] for name in about},
                talk=Conversation(
                    **{name: row[name] for name in said},
                    complete=bool(row["complete"]),
                    models=tuple(models.get(row["id"], ())),
                ),
            )
            for row in rows
        ]

    def finished_videos(self) -> set[int]:
        """The videos that the owner approved at the end."""
        rows = self._db.execute(
            "SELECT project_id FROM steps"
            " WHERE name = 'final_approval' AND state = 'done' AND out_of_date = 0"
        )
        return {row["project_id"] for row in rows}

    def seconds_of(self, project_id: int) -> float | None:
        """The length of the newest finished video, if the edit says it."""
        made = [a.output for a in self.attempts(project_id, "edit") if a.state == "done"]
        seconds = made[-1].get("seconds") if made and isinstance(made[-1], dict) else None
        return seconds if isinstance(seconds, int | float) and seconds > 0 else None

    def add_wait(self, step: str, reason: str, until: datetime) -> None:
        """The limit of the Claude plan is reached, so this work waits."""
        with transaction(self._db):
            self._db.execute(
                "INSERT INTO claude_waits (step, reason, started_at, until) VALUES (?, ?, ?, ?)",
                (step, reason, _now(), until.astimezone(UTC).isoformat(timespec="milliseconds")),
            )

    # --- Lessons ---

    def lessons(self, concept: str | None = None, step: str | None = None) -> list[Lesson]:
        """The lessons of a concept and a step, or all of them, oldest first."""
        rows = self._db.execute(
            "SELECT l.id, l.concept, l.step, l.text, a.note, p.title, l.by_director FROM lessons l"
            " LEFT JOIN approvals a ON a.id = l.approval_id"
            " LEFT JOIN projects p ON p.id = a.project_id"
            " WHERE (:concept IS NULL OR l.concept = :concept)"
            " AND (:step IS NULL OR l.step = :step) ORDER BY l.id",
            {"concept": concept, "step": step},
        )
        return [Lesson(**(dict(row) | {"by_director": bool(row["by_director"])})) for row in rows]

    def notes_to_learn(self) -> list[Note]:
        """The owner's notes that did not become lessons yet, oldest first.

        A note on the concept or the universe is about the style of the whole series. It changes
        them, and would contradict them later as a lesson.
        """
        rows = self._db.execute(
            "SELECT a.id AS approval_id, a.project_id, p.concept, p.title, a.step, a.approved,"
            " a.note AS text FROM approvals a JOIN projects p ON p.id = a.project_id"
            " WHERE NOT a.learned AND trim(a.note) != '' AND a.step NOT IN ('concept', 'universe')"
            " ORDER BY a.id"
        )
        return [Note(**(dict(row) | {"approved": bool(row["approved"])})) for row in rows]

    def save_lessons(self, note: Note, lessons: Sequence[tuple[str, str]]) -> None:
        """Keeps what a note teaches, as (step, text), and never reads that note again."""
        with transaction(self._db):
            changed = self._db.execute(
                "UPDATE approvals SET learned = 1 WHERE id = ? AND NOT learned", (note.approval_id,)
            ).rowcount
            if changed:
                for step, text in lessons:
                    self._add_lesson(note.concept, step, text, note.approval_id)

    def add_lesson(self, concept: str, step: str, text: str) -> None:
        with transaction(self._db):
            self._add_lesson(concept, step, text, None)

    def change_lesson(self, lesson_id: int, text: str) -> None:
        self._one_lesson("UPDATE lessons SET text = :text WHERE id = :id", lesson_id, text)

    def delete_lesson(self, lesson_id: int) -> None:
        self._one_lesson("DELETE FROM lessons WHERE id = :id", lesson_id)

    def _one_lesson(self, change: str, lesson_id: int, text: str = "") -> None:
        with transaction(self._db):
            if not self._db.execute(change, {"id": lesson_id, "text": text}).rowcount:
                raise LookupError(f"There is no lesson {lesson_id}")

    def _add_lesson(
        self,
        concept: str,
        step: str,
        text: str,
        approval_id: int | None,
        by_director: bool = False,
    ) -> None:
        self._db.execute(
            "INSERT INTO lessons (concept, step, text, approval_id, created_at, by_director)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (concept, step, text, approval_id, _now(), by_director),
        )

    def _learn_from_director(
        self, project_id: int, step: str, attempt_id: int, approved: int
    ) -> None:
        """The owner approved the pictures, so what the art director learned is worth keeping.

        `approved` is the attempt that the owner saw.
        """
        output = next(a.output for a in self.attempts(project_id, step) if a.id == attempt_id)
        found = output.get("lessons", []) if isinstance(output, dict) else []
        if not found:
            return
        concept = self.project(project_id).concept
        known = {lesson.text for lesson in self.lessons(concept, step)}
        approval = self._db.execute(
            "SELECT max(id) FROM approvals WHERE attempt_id = ?", (approved,)
        ).fetchone()[0]
        for text in dict.fromkeys(found):
            if text not in known:
                self._add_lesson(concept, step, text, approval, by_director=True)

    # --- Decisions ---

    def approve(
        self,
        project_id: int,
        step: str,
        attempt_id: int,
        note: str = "",
        choice: int | None = None,
        new_title: str | None = None,
        adopts: NewConcept | None = None,
    ) -> None:
        """Approves the exact attempt that the owner looked at.

        `choice` is the position of the chosen item, for a step that offers several. `adopts` is
        the approved concept: the video becomes its first one, and gets the rest of its steps.

        For publishing, that is the attempt of the step before it, such as the final approval.
        """
        if (step == CONCEPT) != (adopts is not None):
            raise NotAllowed("Only the approval of a new concept can give a video its concept")
        with transaction(self._db):
            self._decide(project_id, step, attempt_id, True, note, choice)
            if step == "preview":
                self._learn_from_director(project_id, step, attempt_id, attempt_id)
                if texts := self.attempts(project_id, "texts"):  # the preview shows them
                    self._learn_from_director(project_id, "texts", texts[-1].id, attempt_id)
            if new_title:
                self._db.execute(
                    "UPDATE projects SET title = ? WHERE id = ?", (new_title, project_id)
                )
            if STEP_BY_NAME[step].approval is Approval.BEFORE:
                self._set_step(project_id, step, "waiting")  # it may start now
            else:
                self._step_done(project_id, step)
            if adopts:
                self._adopt(project_id, adopts)

    def _adopt(self, project_id: int, new: NewConcept) -> None:
        if any(project.concept == new.id for project in self.projects()):
            raise NotAllowed(f"Another video already has a concept called {new.id}")
        names = [status.name for status in self.steps(project_id)]
        check_steps([*names, *new.steps])
        self._db.execute(
            "UPDATE projects SET concept = ?, title = ?, theme = ? WHERE id = ?",
            (new.id, new.title, new.theme, project_id),
        )
        self._db.executemany(
            "INSERT INTO steps (project_id, name, position) VALUES (?, ?, ?)",
            [(project_id, name, at) for at, name in enumerate(new.steps, len(names))],
        )

    def reject(
        self, project_id: int, step: str, attempt_id: int, note: str, redo: str | None = None
    ) -> None:
        """Refuses a result. The step stops until the owner asks for a retry.

        `redo` is the step that must read the note, if there are several.
        The owner may instead retry an earlier step, such as the edit of a refused video.
        """
        if STEP_BY_NAME[step].approval is not Approval.AFTER:
            raise NotAllowed(f"There is no result of {step} to refuse")
        with transaction(self._db):
            self._decide(project_id, step, attempt_id, False, note, redo=redo)
            self._set_step(project_id, step, "failed")

    def confirm_fact(self, project_id: int, attempt_id: int, claim: int, note: str) -> None:
        """The owner checked an unproven claim by hand. The note says where they found it.

        Scripts that are already written do not change: the owner can run that step again.
        """
        if not note.strip():
            raise NotAllowed("Say where you checked this fact")
        with transaction(self._db):
            self._check_order(project_id, "fact_check")
            attempts = self.attempts(project_id, "fact_check")
            if not self.step(project_id, "fact_check").finished or attempts[-1].id != attempt_id:
                raise NotAllowed("This is not the latest version. Reload the page and look again")
            claims = attempts[-1].output["claims"]
            if not 1 <= claim <= len(claims) or claims[claim - 1]["label"] != "unproven":
                raise NotAllowed("Only an unproven fact can be confirmed by hand")
            self._db.execute(
                "INSERT OR REPLACE INTO checks_by_hand (attempt_id, claim, note, decided_at)"
                " VALUES (?, ?, ?, ?)",
                (attempt_id, claim, note.strip(), _now()),
            )

    def upload_found(self, attempt_id: int, output: Any) -> None:
        """The channel check found the video, so it was published after all."""
        data = json.dumps(output)
        with transaction(self._db):
            attempt = self._unknown(attempt_id)
            self._close(attempt, "done", output=data, error=attempt.error)
            self._step_done(attempt.project_id, PUBLISH)

    def upload_not_found(self, attempt_id: int, note: str) -> None:
        """The owner confirms that the video is not on the channel, so a retry is allowed."""
        if not note.strip():
            raise ValueError("Say what was checked")
        with transaction(self._db):
            attempt = self._unknown(attempt_id)
            error = f"{attempt.error}. Not found on the channel: {note}"
            self._close(attempt, "failed", error=error)
            self._set_step(attempt.project_id, PUBLISH, "failed")

    # --- Rules ---

    def _check_can_start(self, project_id: int, name: str) -> None:
        step = self.step(project_id, name)
        running = self._db.execute("SELECT 1 FROM attempts WHERE state = 'running'").fetchone()
        if running:
            raise NotAllowed("Another job is running. Only one can run at a time")
        self._check_order(project_id, name)
        if STEP_BY_NAME[name].approval is Approval.BEFORE and not self._is_confirmed(
            project_id, step
        ):
            raise NotAllowed(f"The owner must confirm before {name} starts")

    def _check_can_retry(self, project_id: int, step: str) -> None:
        if STEP_BY_NAME[step].approval is Approval.BEFORE:
            raise NotAllowed(f"Confirm {step} to try it again")
        if any(status.state == "running" for status in self.steps(project_id)):
            raise NotAllowed("Wait until this video's current step has finished")
        if not self.attempts(project_id, step):
            raise NotAllowed(f"The step {step} has not run yet")
        if step == CONCEPT and self.step(project_id, step).finished:
            raise NotAllowed("This concept is approved, and other videos may already use it")
        self._check_order(project_id, step)

    def _check_order(self, project_id: int, name: str) -> None:
        """The earlier steps must be finished, and a published video no longer changes."""
        steps = self.steps(project_id)
        step = self.step(project_id, name)
        if step.state == "unknown":
            raise NotAllowed("Check whether the video is already on the channel first")
        for attempt in self.attempts(project_id, PUBLISH):
            if attempt.state == "done" and (name == PUBLISH or self._is_before_publish(name)):
                raise NotAllowed("This video is already published")
            if attempt.state == "unknown":
                raise NotAllowed("Check whether the video is already on the channel first")
        for earlier in steps[: steps.index(step)]:
            if not earlier.finished:
                raise NotAllowed(f"The step {earlier.name} must be finished first")

    @staticmethod
    def _is_before_publish(name: str) -> bool:
        names = list(STEP_BY_NAME)
        return names.index(name) < names.index(PUBLISH)

    def _is_confirmed(self, project_id: int, step: StepStatus) -> bool:
        if step.state != "waiting":
            return False
        decision = self._db.execute(
            "SELECT attempt_id, approved FROM approvals WHERE project_id = ? AND step = ?"
            " ORDER BY id DESC LIMIT 1",
            (project_id, step.name),
        ).fetchone()
        wanted = self.attempt_to_approve(project_id, step.name)
        return bool(decision and decision["approved"] and decision["attempt_id"] == wanted.id)

    def attempt_to_approve(self, project_id: int, step: str) -> Attempt | None:
        """The attempt that the owner must look at before deciding on this step."""
        if STEP_BY_NAME[step].approval is Approval.BEFORE:
            names = [status.name for status in self.steps(project_id)]
            step = names[names.index(step) - 1]
        attempts = self.attempts(project_id, step)
        return attempts[-1] if attempts else None

    def _decide(
        self,
        project_id: int,
        step: str,
        attempt_id: int,
        approved: bool,
        note: str,
        choice: int | None = None,
        redo: str | None = None,
    ) -> None:
        status = self.step(project_id, step)
        before = STEP_BY_NAME[step].approval is Approval.BEFORE
        # A failed upload needs a new confirmation before it is tried again.
        allowed = ("needs_approval", "failed") if before else ("needs_approval",)
        if status.state not in allowed:
            raise NotAllowed(f"The step {step} is not waiting for a decision")
        if before:
            steps = self.steps(project_id)
            unfinished = [s.name for s in steps[: steps.index(status)] if not s.finished]
            if unfinished:
                raise NotAllowed(f"The step {unfinished[0]} must be finished first")
        elif status.out_of_date:
            raise NotAllowed(f"The step {step} is out of date. Run it again first")
        latest = self.attempt_to_approve(project_id, step)
        if latest is None or latest.id != attempt_id:
            raise NotAllowed("This is not the latest version. Reload the page and look again")
        self._db.execute(
            "INSERT INTO approvals"
            " (project_id, step, attempt_id, approved, note, choice, redo, decided_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (project_id, step, attempt_id, int(approved), note, choice, redo, _now()),
        )

    # --- Small helpers, always called inside a transaction ---

    def _step_done(self, project_id: int, name: str) -> None:
        self._set_step(project_id, name, "done")
        names = [status.name for status in self.steps(project_id)]
        following = names[names.index(name) + 1 :][:1]
        if following and STEP_BY_NAME[following[0]].approval is Approval.BEFORE:
            self._set_step(project_id, following[0], "needs_approval")

    def _set_step(self, project_id: int, name: str, state: str) -> None:
        self._db.execute(
            "UPDATE steps SET state = ?, out_of_date = 0 WHERE project_id = ? AND name = ?",
            (state, project_id, name),
        )

    def _outdate_later_steps(self, project_id: int, name: str) -> None:
        """Marks the later steps that were already tried as out of date."""
        later = "project_id = :project AND position > (SELECT position FROM steps WHERE"
        later += " project_id = :project AND name = :name)"
        tried = "EXISTS (SELECT 1 FROM attempts a WHERE a.project_id = steps.project_id"
        tried += " AND a.step = steps.name)"
        values = {"project": project_id, "name": name}
        self._db.execute(
            f"UPDATE steps SET out_of_date = 1 WHERE {later} AND {tried}",  # noqa: S608 - fixed text
            values,
        )
        self._db.execute(
            f"UPDATE steps SET state = 'waiting' WHERE {later} AND NOT {tried}",  # noqa: S608
            values,
        )

    def _stop(self, attempt: Attempt, state: str, error: str) -> None:
        self._close(attempt, state, error=error)
        self._set_step(attempt.project_id, attempt.step, state)

    def _close(
        self, attempt: Attempt, state: str, output: str | None = None, error: str | None = None
    ) -> None:
        self._db.execute(
            "UPDATE attempts SET state = ?, output = ?, error = ?, finished_at = ? WHERE id = ?",
            (state, output, error, _now(), attempt.id),
        )

    def _running(self, attempt_id: int) -> Attempt:
        return self._attempt_in(attempt_id, "running")

    def _unknown(self, attempt_id: int) -> Attempt:
        return self._attempt_in(attempt_id, "unknown")

    def _attempt_in(self, attempt_id: int, state: str) -> Attempt:
        row = self._db.execute("SELECT * FROM attempts WHERE id = ?", (attempt_id,)).fetchone()
        if row is None:
            raise LookupError(f"There is no attempt {attempt_id}")
        if row["state"] != state:
            raise NotAllowed(f"This attempt is {row['state']}, not {state}")
        return self._attempt(row)

    @staticmethod
    def _attempt(row: sqlite3.Row) -> Attempt:
        values = dict(row)
        values["input"] = json.loads(values["input"])
        values["output"] = None if values["output"] is None else json.loads(values["output"])
        return Attempt(**values)
