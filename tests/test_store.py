import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from shorts_studio.database import open_database
from shorts_studio.steps import STEPS
from shorts_studio.store import NotAllowed, Store

ALL = [step.name for step in STEPS]


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "studio.db"


@pytest.fixture
def store(path: Path) -> Iterator[Store]:
    with closing(open_database(path)) as connection:
        yield Store(connection)


@pytest.fixture
def video(store: Store) -> int:
    return store.create_project("last_60_seconds", "Pompeii", ALL)


def run(store: Store, video: int, step: str) -> int:
    """Runs a step successfully, with the owner's approval where it is needed."""
    if step == "publish":
        store.approve(video, step, store.attempts(video, "final_approval")[-1].id)
    attempt = store.start(video, step, {"for": step})
    store.finish(attempt, {"made": step})
    if store.step(video, step).state == "needs_approval":
        store.approve(video, step, attempt)
    return attempt


def run_until(store: Store, video: int, last: str) -> None:
    """Runs every step before `last`."""
    for step in ALL[: ALL.index(last)]:
        run(store, video, step)


def states(store: Store, video: int) -> dict[str, str]:
    return {s.name: s.state + (" (old)" if s.out_of_date else "") for s in store.steps(video)}


# --- Going through the steps ---


def test_whole_video_can_be_made(store: Store, video: int) -> None:
    for step in ALL:
        assert store.current_step(video).name == step
        run(store, video, step)
    assert store.current_step(video) is None


def test_steps_cannot_be_skipped(store: Store, video: int) -> None:
    with pytest.raises(NotAllowed, match="market_study must be finished first"):
        store.start(video, "universe")


def test_result_waits_for_approval(store: Store, video: int) -> None:
    run(store, video, "market_study")
    attempt = store.start(video, "universe")
    store.finish(attempt, {"ideas": 3})
    assert store.step(video, "universe").state == "needs_approval"
    with pytest.raises(NotAllowed, match="universe must be finished first"):
        store.start(video, "idea")
    store.approve(video, "universe", attempt)
    store.start(video, "idea")


def test_rejected_result_can_be_tried_again(store: Store, video: int) -> None:
    run(store, video, "market_study")
    first = store.start(video, "universe")
    store.finish(first)
    store.reject(video, "universe", first, "Too close to another video")
    assert store.step(video, "universe").state == "failed"
    assert store.last_refusal(video, "universe") == "Too close to another video"
    with pytest.raises(NotAllowed, match="not waiting for a decision"):
        store.approve(video, "universe", first)
    second = store.start(video, "universe")
    store.finish(second)
    with pytest.raises(NotAllowed, match="not the latest version"):
        store.approve(video, "universe", first)
    store.approve(video, "universe", second)
    assert store.step(video, "universe").finished


def test_only_one_job_runs_at_a_time(store: Store, video: int) -> None:
    other = store.create_project("last_60_seconds", "Another", ALL)
    store.start(video, "market_study")
    with pytest.raises(NotAllowed, match="Another job is running"):
        store.start(other, "market_study")


# --- Retrying ---


def test_every_attempt_is_kept(store: Store, video: int) -> None:
    first = store.start(video, "market_study", {"theme": "Rome"})
    store.fail(first, "No answer")
    second = store.start(video, "market_study", {"theme": "ancient Rome"})
    store.finish(second, {"topics": ["Pompeii"]})
    one, two = store.attempts(video, "market_study")
    assert (one.number, one.state, one.error) == (1, "failed", "No answer")
    assert (two.number, two.state, two.output) == (2, "done", {"topics": ["Pompeii"]})
    assert one.input == {"theme": "Rome"}
    assert one.finished_at >= one.started_at


def test_retry_makes_later_steps_out_of_date(store: Store, video: int) -> None:
    run_until(store, video, "voice")
    store.start(video, "fact_check")
    now = states(store, video)
    assert now["idea"] == "done"
    assert now["fact_check"] == "running"
    assert now["script"] == "done (old)"
    assert now["voice"] == "waiting"
    assert len(store.attempts(video, "script")) == 1


def test_out_of_date_result_cannot_be_approved_or_used(store: Store, video: int) -> None:
    run_until(store, video, "script")
    script = store.start(video, "script")
    store.finish(script)
    run(store, video, "fact_check")
    with pytest.raises(NotAllowed, match="out of date"):
        store.approve(video, "script", script)
    with pytest.raises(NotAllowed, match="script must be finished first"):
        store.start(video, "voice")


def test_closed_attempt_cannot_change(store: Store, video: int) -> None:
    attempt = run(store, video, "market_study")
    with pytest.raises(NotAllowed, match="done, not running"):
        store.fail(attempt, "Too late")


def test_app_that_stopped_can_retry_after_restarting(path: Path) -> None:
    with closing(open_database(path)) as connection:
        store = Store(connection)
        video = store.create_project("last_60_seconds", "Pompeii", ALL)
        store.start(video, "market_study")
    with closing(open_database(path)) as connection:
        store = Store(connection)
        assert [attempt.step for attempt in store.recover()] == ["market_study"]
        assert store.step(video, "market_study").state == "failed"
        assert store.recover() == []
        run(store, video, "market_study")


def test_retry_puts_a_step_back_in_line(store: Store, video: int) -> None:
    run_until(store, video, "voice")
    store.retry(video, "fact_check")
    now = states(store, video)
    assert (now["idea"], now["fact_check"]) == ("done", "waiting")
    assert now["script"] == "done (old)"
    assert store.next_job() == (video, "fact_check")
    assert len(store.attempts(video, "fact_check")) == 1  # the worker makes the new one


def test_retry_that_makes_no_sense_is_refused(store: Store, video: int) -> None:
    with pytest.raises(NotAllowed, match="not run yet"):
        store.retry(video, "market_study")
    run(store, video, "market_study")
    store.start(video, "universe")
    with pytest.raises(NotAllowed, match="Wait until"):
        store.retry(video, "market_study")


def test_next_job_leaves_failed_steps_to_the_owner(store: Store, video: int) -> None:
    store.fail(store.start(video, "market_study"), "No answer")
    assert store.next_job() is None
    newer = store.create_project("last_60_seconds", "Another", ALL)
    assert store.next_job() == (newer, "market_study")
    store.retry(video, "market_study")
    assert store.next_job() == (video, "market_study")


def test_nothing_else_starts_while_a_job_runs(store: Store, video: int) -> None:
    store.create_project("last_60_seconds", "Another", ALL)
    store.start(video, "market_study")
    assert store.next_job() is None


# --- Publishing never happens twice ---


@pytest.fixture
def ready(store: Store, video: int) -> int:
    run_until(store, video, "publish")
    return video


def confirm(store: Store, video: int) -> None:
    store.approve(video, "publish", store.attempts(video, "final_approval")[-1].id)


def test_publishing_needs_a_click(store: Store, ready: int) -> None:
    assert store.step(ready, "publish").state == "needs_approval"
    with pytest.raises(NotAllowed, match="must confirm"):
        store.start(ready, "publish")
    confirm(store, ready)
    store.start(ready, "publish")


def test_confirmation_is_lost_when_the_video_changes(store: Store, ready: int) -> None:
    confirm(store, ready)
    old = store.attempts(ready, "final_approval")[-1].id
    for step in ("edit", "details", "final_approval"):
        run(store, ready, step)
    with pytest.raises(NotAllowed, match="must confirm"):
        store.start(ready, "publish")
    with pytest.raises(NotAllowed, match="not the latest version"):
        store.approve(ready, "publish", old)


def test_failed_upload_needs_a_new_confirmation(store: Store, ready: int) -> None:
    confirm(store, ready)
    store.fail(store.start(ready, "publish"), "Not signed in")
    with pytest.raises(NotAllowed, match="Confirm publish"):
        store.retry(ready, "publish")
    with pytest.raises(NotAllowed, match="must confirm"):
        store.start(ready, "publish")
    confirm(store, ready)
    store.start(ready, "publish")


def test_interrupted_upload_is_unknown_and_blocks_everything(store: Store, ready: int) -> None:
    confirm(store, ready)
    store.start(ready, "publish")
    store.recover()
    assert store.step(ready, "publish").state == "unknown"
    for step in ("publish", "edit", "analytics"):
        with pytest.raises(NotAllowed, match="already on the channel"):
            store.start(ready, step)
    with pytest.raises(NotAllowed, match="not waiting for a decision"):
        confirm(store, ready)


def test_interrupted_upload_that_is_found_is_done(store: Store, ready: int) -> None:
    confirm(store, ready)
    attempt = store.start(ready, "publish")
    store.lose_track(attempt, "Connection lost")
    store.upload_found(attempt, {"youtube_id": "abc"})
    assert store.step(ready, "publish").finished
    assert store.attempts(ready, "publish")[-1].output == {"youtube_id": "abc"}


def test_interrupted_upload_that_is_not_found_can_be_retried(store: Store, ready: int) -> None:
    confirm(store, ready)
    attempt = store.start(ready, "publish")
    store.lose_track(attempt, "Connection lost")
    with pytest.raises(ValueError, match="what was checked"):
        store.upload_not_found(attempt, " ")
    store.upload_not_found(attempt, "Looked in YouTube Studio")
    with pytest.raises(NotAllowed, match="must confirm"):
        store.start(ready, "publish")
    run(store, ready, "publish")


def test_published_video_cannot_be_published_or_changed(store: Store, ready: int) -> None:
    run(store, ready, "publish")
    for step in ("publish", "script"):
        with pytest.raises(NotAllowed, match="already published"):
            store.start(ready, step)
    with pytest.raises(NotAllowed):
        confirm(store, ready)
    with pytest.raises(NotAllowed, match="already published"):
        store.retry(ready, "edit")
    run(store, ready, "analytics")
    run(store, ready, "analytics")  # results can be read again


def test_only_publishing_can_be_unknown(store: Store, video: int) -> None:
    attempt = store.start(video, "market_study")
    with pytest.raises(NotAllowed, match="Only publishing"):
        store.lose_track(attempt, "Connection lost")


def test_database_itself_refuses_a_second_publication(path: Path, store: Store, ready: int) -> None:
    run(store, ready, "publish")
    with closing(open_database(path)) as other, pytest.raises(sqlite3.IntegrityError):
        other.execute(
            "INSERT INTO attempts (project_id, step, number, state, input, started_at)"
            " VALUES (?, 'publish', 2, 'done', 'null', '')",
            (ready,),
        )


def test_missing_video_or_step_is_reported(store: Store) -> None:
    with pytest.raises(LookupError, match="no video 99"):
        store.steps(99)
    race = store.create_project("marble_race", "Race", ["idea", "shot_list"])
    with pytest.raises(LookupError, match="no step voice"):
        store.start(race, "voice")
