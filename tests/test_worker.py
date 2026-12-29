import threading
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from shorts_studio.cli import main
from shorts_studio.database import open_database
from shorts_studio.demo import run_demo
from shorts_studio.fakes import fake_modules
from shorts_studio.modules import NothingUploaded
from shorts_studio.store import Store
from shorts_studio.worker import AlreadyRunning, Job, Worker, only_worker

STEPS = ["idea", "edit", "final_approval", "publish"]


@pytest.fixture
def store(tmp_path: Path) -> Iterator[Store]:
    with closing(open_database(tmp_path / "studio.db")) as connection:
        yield Store(connection)


@pytest.fixture
def video(store: Store) -> int:
    return store.create_project("test", "Test", STEPS)


def make_worker(store: Store, tmp_path: Path, **functions) -> Worker:
    simple = {step: lambda job: {"made": job.step} for step in STEPS}
    return Worker(store, simple | functions, fake_modules(), tmp_path)


def approve(store: Store, video: int, step: str) -> None:
    looked_at = "final_approval" if step == "publish" else step
    store.approve(video, step, store.attempts(video, looked_at)[-1].id)


def run_to_publish(store: Store, video: int, worker: Worker) -> None:
    assert worker.run_next()
    approve(store, video, "idea")
    assert worker.run_next()
    assert worker.run_next()
    approve(store, video, "final_approval")
    assert not worker.run_next()  # it waits for the owner
    approve(store, video, "publish")


def test_demo_goes_through_every_step() -> None:
    lines: list[str] = []
    channel = run_demo(lines.append)
    assert "All steps finished" in lines[-1]
    [video] = channel.videos.values()
    assert video["title"] == "Demo video"
    assert "synthetic voice" in video["description"]
    assert "SS-" in video["description"]


def test_demo_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["demo"]) == 0
    assert "All steps finished" in capsys.readouterr().out


def test_step_receives_earlier_results(store: Store, video: int, tmp_path: Path) -> None:
    jobs: list[Job] = []
    worker = make_worker(store, tmp_path, edit=jobs.append)
    worker.run_next()
    approve(store, video, "idea")
    worker.run_next()
    [job] = jobs
    idea = store.attempts(video, "idea")[-1]
    assert job.results == {"idea": {"made": "idea"}}
    assert job.input == {"uses_attempts": {"idea": idea.id}}
    assert store.attempts(video, "edit")[-1].input == job.input
    assert job.folder.is_dir()


def test_error_is_saved_and_step_waits_for_a_retry(store, video, tmp_path) -> None:
    answers = [RuntimeError("No answer"), {"idea": 1}]

    def idea(job: Job):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    worker = make_worker(store, tmp_path, idea=idea)
    assert worker.run_next()
    failed = store.attempts(video, "idea")[-1]
    assert (failed.state, failed.error) == ("failed", "No answer")
    details = tmp_path / "videos" / str(video) / "idea" / "1" / "error.txt"
    assert "RuntimeError" in details.read_text(encoding="utf-8")
    assert not worker.run_next()
    store.retry(video, "idea")
    assert worker.run_next()
    assert store.step(video, "idea").state == "needs_approval"


def test_result_that_cannot_be_saved_is_an_error(store, video, tmp_path) -> None:
    make_worker(store, tmp_path, idea=lambda job: {"file": job.folder}).run_next()
    assert store.step(video, "idea").state == "failed"


def test_step_that_is_not_built_yet_waits_for_a_newer_app(store, video, tmp_path) -> None:
    assert not Worker(store, {}, fake_modules(), tmp_path).run_next()
    assert store.attempts(video, "idea") == []
    assert make_worker(store, tmp_path).run_next()


def test_refusal_is_passed_to_the_next_try(store, video, tmp_path) -> None:
    feedback: list[str | None] = []
    worker = make_worker(store, tmp_path, idea=lambda job: feedback.append(job.feedback))
    worker.run_next()
    store.reject(video, "idea", store.attempts(video, "idea")[-1].id, "Too long")
    assert not worker.run_next()
    store.retry(video, "idea")
    worker.run_next()
    assert feedback == [None, "Too long"]


def test_later_steps_run_again_after_a_retry(store, video, tmp_path) -> None:
    worker = make_worker(store, tmp_path)
    run_to_publish(store, video, worker)
    store.retry(video, "edit")
    assert worker.run_next()
    assert worker.run_next()
    assert len(store.attempts(video, "final_approval")) == 2
    assert not worker.run_next()  # both approvals are needed again
    assert store.attempts(video, "publish") == []


@pytest.mark.parametrize(
    ("error", "state"),
    [
        (ConnectionError("Connection lost"), "unknown"),
        (NothingUploaded("Not signed in"), "failed"),
    ],
)
def test_upload_error_is_unknown_unless_nothing_was_sent(
    store, video, tmp_path, error, state
) -> None:
    def publish(job: Job):
        raise error

    worker = make_worker(store, tmp_path, publish=publish)
    run_to_publish(store, video, worker)
    assert worker.run_next()
    attempt = store.attempts(video, "publish")[-1]
    assert attempt.state == state
    assert attempt.input["code"].startswith("SS-")
    assert not worker.run_next()


def test_uploaded_video_with_an_unsaved_result_is_unknown(store, video, tmp_path) -> None:
    worker = make_worker(store, tmp_path, publish=lambda job: {"not": {"json"}})
    run_to_publish(store, video, worker)
    worker.run_next()
    assert store.step(video, "publish").state == "unknown"


def test_worker_recovers_then_stops_when_asked(store, video, tmp_path) -> None:
    store.start(video, "idea")  # as if the app had stopped here
    other = store.create_project("test", "Other", STEPS)
    stop = threading.Event()

    def idea(job: Job):
        stop.set()

    make_worker(store, tmp_path, idea=idea).run(stop, pause=0)
    assert store.step(video, "idea").state == "failed"
    assert store.step(other, "idea").state == "needs_approval"


def test_only_one_worker_uses_the_folder(tmp_path: Path) -> None:
    with only_worker(tmp_path):
        with pytest.raises(AlreadyRunning), only_worker(tmp_path):
            pass
    with only_worker(tmp_path):
        pass
