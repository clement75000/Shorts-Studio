"""The owner's notes on one video become lessons for the next ones. Claude is always fake."""

from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from shorts_studio.database import MIGRATIONS, open_database
from shorts_studio.fakes import fake_modules
from shorts_studio.lessons import for_prompt
from shorts_studio.modules import PlanLimit
from shorts_studio.store import Store
from shorts_studio.worker import Worker

NOTE = "The script gives away the ending"
LESSON = "Do not reveal the ending before the last line"
ANSWER = {"lessons": [{"for": "script", "lesson": LESSON}]}


class Studio:
    def __init__(self, connection, folder: Path):
        self.store, self.modules, self.jobs = Store(connection), fake_modules(), []

        def work(job):
            self.jobs.append(job)
            return {"lines": [f"{job.project.title} {job.step}"]}

        functions = dict.fromkeys(("universe", "script", "shot_list", "preview"), work)
        self.worker = Worker(self.store, functions, self.modules, folder, learns=True)

    def video(self, concept: str = "rome", steps=("script",)) -> int:
        return self.store.create_project(concept, f"A {concept} video", steps)

    def answer(self, *answers) -> None:
        self.modules.claude.answers = list(answers)

    def refuse(self, video: int, step: str = "script", note: str = NOTE) -> None:
        self.store.reject(video, step, self.store.attempts(video, step)[-1].id, note)

    @property
    def texts(self) -> list[str]:
        return [lesson.text for lesson in self.store.lessons()]


@pytest.fixture
def studio(tmp_path: Path) -> Iterator[Studio]:
    with closing(open_database(tmp_path / "studio.db")) as connection:
        yield Studio(connection, tmp_path)


@pytest.fixture
def refused(studio: Studio) -> Studio:
    first = studio.video()
    studio.worker.run_next()
    studio.refuse(first)
    return studio


def test_a_refusal_helps_the_next_videos(refused: Studio) -> None:
    refused.answer(ANSWER)
    refused.worker.run_next()
    [prompt] = refused.modules.claude.prompts
    assert NOTE in prompt
    assert "refused (script)" in prompt
    assert "A rome video script" in prompt  # what the owner looked at
    [lesson] = refused.store.lessons()
    assert (lesson.text, lesson.note, lesson.title) == (LESSON, NOTE, "A rome video")

    later = refused.video()
    refused.worker.run_next()
    assert refused.jobs[-1].lessons == [LESSON]
    assert refused.jobs[-1].feedback is None
    assert refused.store.attempts(later, "script")[0].input["lessons"] == [LESSON]
    assert len(refused.modules.claude.prompts) == 1  # a note is read once


def test_lessons_stay_with_their_concept_and_step(refused: Studio) -> None:
    refused.answer(ANSWER)
    refused.video("marbles")
    refused.worker.run_next()
    assert refused.jobs[-1].lessons == []
    refused.store.add_lesson("marbles", "shot_list", "Show the whole track")
    video = refused.video("marbles", ("shot_list",))
    while refused.worker.run_next():
        pass
    assert refused.store.attempts(video, "shot_list")
    assert {job.step: job.lessons for job in refused.jobs}["shot_list"] == ["Show the whole track"]


def test_a_note_about_one_video_only_teaches_nothing(refused: Studio) -> None:
    refused.answer({"lessons": []})
    refused.worker.run_next()
    assert refused.texts == []
    assert refused.store.notes_to_learn() == []


def test_a_refused_style_teaches_nothing(studio: Studio) -> None:
    video = studio.video(steps=("universe",))
    studio.worker.run_next()
    studio.refuse(video, "universe", "Use a cartoon style")
    studio.store.retry(video, "universe")
    studio.answer({"lessons": [{"for": "preview", "lesson": "Use a cartoon style"}]})
    studio.worker.run_next()
    assert studio.jobs[-1].feedback == "Use a cartoon style"  # the new proposal still gets it
    assert studio.modules.claude.prompts == []
    assert studio.texts == []


def test_claude_is_told_that_a_style_is_not_a_lesson(refused: Studio) -> None:
    refused.answer({"lessons": []})
    refused.worker.run_next()
    assert "The style of the series is never a lesson" in refused.modules.claude.prompts[0]


def test_known_lessons_are_not_learned_twice(refused: Studio) -> None:
    refused.store.add_lesson("rome", "script", "Start with a question")
    refused.answer(ANSWER)
    refused.worker.run_next()
    assert "- Start with a question" in refused.modules.claude.prompts[0]


@pytest.mark.parametrize(
    "problem",
    [
        RuntimeError("no internet"),
        PlanLimit("The plan is full", datetime.now(UTC) + timedelta(hours=1)),
        {"lessons": [{"for": "publish", "lesson": "x"}]},
        {"lessons": [{"for": "script", "lesson": " "}]},
        {"lessons": [{"for": "script", "lesson": "x" * 301}]},
        {"lessons": [{"for": "script", "lesson": "x"}] * 4},
        {"lessons": None},
        [],
    ],
)
def test_videos_go_on_if_learning_fails(refused: Studio, problem) -> None:
    refused.answer(problem)
    refused.video()
    assert refused.worker.run_next()
    assert len(refused.jobs) == 2
    refused.worker.run_next()
    assert len(refused.modules.claude.prompts) == 1  # it does not ask again at once
    assert refused.texts == []
    assert len(refused.store.notes_to_learn()) == 1  # and the note is not lost


def test_what_claude_cannot_fix_is_kept_for_the_app(refused: Studio) -> None:
    refused.answer({"lessons": [{"for": "app", "lesson": "Make people walk naturally"}]})
    refused.worker.run_next()
    refused.video()
    refused.worker.run_next()
    assert refused.texts == ["Make people walk naturally"]
    assert refused.jobs[-1].lessons == []


def test_a_note_on_the_preview_comes_with_the_shots(studio: Studio) -> None:
    video = studio.video(steps=("shot_list", "preview"))
    studio.worker.run_next()
    studio.worker.run_next()
    studio.refuse(video, "preview", "Too dark")
    studio.answer({"lessons": []})
    studio.worker.run_next()
    assert "A rome video shot_list" in studio.modules.claude.prompts[0]


def test_deleting_a_lesson_does_not_bring_it_back(refused: Studio) -> None:
    refused.answer(ANSWER)
    refused.worker.run_next()
    refused.store.delete_lesson(refused.store.lessons()[0].id)
    refused.worker.run_next()
    assert refused.texts == []


def test_the_rules_win_over_the_lessons() -> None:
    assert for_prompt([]) == ""
    assert "the rule wins" in for_prompt([LESSON])
    assert f"- {LESSON}" in for_prompt([LESSON])


def test_notes_from_before_the_update_are_learned_too(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "old.db"
    with monkeypatch.context() as old:
        old.setattr("shorts_studio.database.MIGRATIONS", MIGRATIONS[:4])
        with closing(open_database(path)) as connection:
            studio = Store(connection)
            video = studio.create_project("rome", "Old", ["script"])
            attempt = studio.start(video, "script")
            studio.finish(attempt, {})
            # Written as that version did it: today's code knows newer columns.
            connection.execute(
                "INSERT INTO approvals (project_id, step, attempt_id, approved, note, decided_at)"
                " VALUES (?, 'script', ?, 0, ?, '2026-01-01')",
                (video, attempt, NOTE),
            )
    with closing(open_database(path)) as connection:
        assert [note.text for note in Store(connection).notes_to_learn()] == [NOTE]
