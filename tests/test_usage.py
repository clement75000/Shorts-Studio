"""What each conversation with Claude used, and where it is saved."""

import json
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from shorts_studio import usage, usage_import
from shorts_studio.database import open_database
from shorts_studio.fakes import fake_modules
from shorts_studio.lessons import learn
from shorts_studio.modules import Paused, PlanLimit
from shorts_studio.skill_log import at_work
from shorts_studio.steps import attempt_folder
from shorts_studio.store import Store
from shorts_studio.worker import Worker, looks_folder


def sums(new=10, kept=200, again=4000, written=30, cost=0.5, **more) -> dict:
    counts = {"inputTokens": new, "cacheCreationInputTokens": kept}
    counts |= {"cacheReadInputTokens": again, "outputTokens": written}
    return counts | {"costUSD": cost, "costBasis": "list"} | more


def result(**values) -> dict:
    return {"type": "result", "num_turns": 2, "duration_ms": 61_000} | values


def said(name: str, **told) -> dict:
    return {"type": "assistant", "message": {"id": name, "model": "big", "usage": told}}


def measure(*events: dict, error: BaseException | None = None) -> list[usage.Conversation]:
    saved: list[usage.Conversation] = []
    with usage.recorded(saved.append), usage.about("script"):
        meter = usage.Meter()
        for event in events:
            meter.event(event)
        meter.close(error)
    return saved


@pytest.fixture
def store(tmp_path: Path) -> Iterator[Store]:
    with closing(open_database(tmp_path / "studio.db")) as connection:
        yield Store(connection)


def rows(store: Store, table: str) -> list[dict]:
    return [dict(row) for row in store._db.execute(f"SELECT * FROM {table}")]  # noqa: S608


# --- One conversation ---


def test_every_model_counts_also_the_helpers() -> None:
    told = {"input_tokens": 10, "output_tokens": 30}  # only of the main model
    [talk] = measure(result(usage=told, modelUsage={"big": sums(), "small": sums(cost=0.1)}))
    assert [(one.model, one.value) for one in talk.models] == [("big", 0.5), ("small", 0.1)]
    assert talk.models[0] == usage.ModelUse("big", 10, 200, 4000, 30, 0.5)
    assert (talk.task, talk.seconds, talk.turns) == ("script", 61, 2)
    assert (talk.ended, talk.complete) == ("answered", True)


def test_the_names_of_one_model_are_one_model() -> None:
    both = {"big[1m]": sums(canonicalModel="big"), "big": sums()}
    [talk] = measure(result(modelUsage=both))
    assert talk.models == (usage.ModelUse("big", 20, 400, 8000, 60, 1.0),)


def test_only_the_last_sum_counts_because_it_grows() -> None:
    first, last = {"big": sums(written=5)}, {"big": sums(written=30)}
    [talk] = measure(result(modelUsage=first), result(modelUsage=last))
    assert talk.models[0].written == 30


@pytest.mark.parametrize("price", [{"cost": 0}, {"costBasis": "unknown"}, {"cost": "a lot"}])
def test_a_model_without_a_price_has_no_value(price: dict) -> None:
    [talk] = measure(result(modelUsage={"new": sums(**price)}))
    assert talk.models[0].value is None


def test_an_older_claude_code_only_says_the_sum() -> None:
    told = {"input_tokens": 1, "cache_creation_input_tokens": 2}
    told |= {"cache_read_input_tokens": 3, "output_tokens": 4}
    [talk] = measure(result(usage=told, modelUsage={"big": {}}))
    assert talk.models == (usage.ModelUse("big", 1, 2, 3, 4, None),)


def test_a_cut_conversation_keeps_what_was_sent() -> None:
    first = {"input_tokens": 5, "cache_read_input_tokens": 100, "output_tokens": 1}
    events = [said("a", **first), said("a", **first), said("b", input_tokens=7)]
    [talk] = measure(*events, error=Paused("The app was closed"))
    assert talk.models == (usage.ModelUse("big", 12, 0, 100, 0, None),)
    assert (talk.ended, talk.complete) == ("stopped", False)
    # After a crash, there can be a result with only zeros
    [talk] = measure(*events, result(usage={}, modelUsage={}), error=ValueError("crash"))
    assert (talk.models[0].fresh, talk.ended, talk.complete) == (12, "failed", False)


@pytest.mark.parametrize(
    ("error", "ended"),
    [(PlanLimit("Full"), "limit"), (ValueError("Bad"), "failed"), (KeyboardInterrupt(), "stopped")],
)
def test_why_a_conversation_ended(error: BaseException, ended: str) -> None:
    [talk] = measure(result(modelUsage={"big": sums()}), error=error)
    assert talk.ended == ended


def test_nothing_is_noted_if_claude_did_nothing() -> None:
    assert measure(error=ValueError("It did not start")) == []


@pytest.mark.parametrize(
    "strange",
    [
        {"type": "assistant", "message": 3},
        {"type": "assistant", "message": {"usage": []}},
        {"type": "result", "usage": 3, "modelUsage": [1]},
        {"type": "result", "modelUsage": {"big": 3}},
        {"type": "result", "modelUsage": {"big": {"inputTokens": "many", "costUSD": None}}},
    ],
)
def test_strange_numbers_never_stop_a_step(strange: dict) -> None:
    measure(strange)


def test_a_problem_with_saving_never_stops_a_step(caplog: pytest.LogCaptureFixture) -> None:
    def broken(_: usage.Conversation) -> None:
        raise OSError("The disk is full")

    with usage.recorded(broken):
        meter = usage.Meter()
        meter.event(result(modelUsage={"big": sums()}))
        meter.close()
    assert "could not be noted" in caplog.text


def test_the_owner_sees_that_some_work_was_cut() -> None:
    with usage.collect() as used:
        measure(said("a", input_tokens=5), error=Paused("closed"))
    assert "1 of them cut short" in usage.describe(usage.add_up(used))


# --- Saved with its video ---


def use_claude(**changes) -> None:
    meter = usage.Meter()
    meter.event(result(modelUsage={"big": sums(**changes)}))
    meter.close()


def make_worker(store: Store, folder: Path, work, **more) -> Worker:
    return Worker(store, {"idea": work, "fact_check": work}, fake_modules(), folder, **more)


def test_the_worker_saves_what_a_step_used(store: Store, tmp_path: Path) -> None:
    def idea(job) -> dict:
        with at_work(job, "ideas", None):
            use_claude()
        use_claude()  # without a task
        return {}

    video = store.create_project("test", "Test", ["idea"])
    make_worker(store, tmp_path, idea).run_next()
    use_claude()  # outside a step: it belongs to nothing
    talks = rows(store, "claude_talks")
    attempt = store.attempts(video, "idea")[0].id
    assert [(t["project_id"], t["attempt_id"], t["step"], t["task"]) for t in talks] == [
        (video, attempt, "idea", "ideas"),
        (video, attempt, "idea", ""),
    ]
    assert [row["value"] for row in rows(store, "claude_models")] == [0.5, 0.5]


def test_the_new_looks_are_saved_too(store: Store, tmp_path: Path) -> None:
    video = store.create_project("test", "Test", ["idea"])
    asked = store.ask_for_looks("world", video, {})
    make_worker(store, tmp_path, lambda _: {}, looks=lambda _: use_claude()).run_next()
    [talk] = rows(store, "claude_talks")
    assert (talk["step"], talk["look_request_id"], talk["attempt_id"]) == ("looks", asked, None)


def test_a_wait_for_the_plan_is_noted_once(store: Store, tmp_path: Path) -> None:
    until = datetime.now(UTC) + timedelta(hours=2)

    def full(_) -> None:
        raise PlanLimit("Your Claude plan's limit is reached", until)

    store.create_project("test", "Test", ["idea"])
    worker = make_worker(store, tmp_path, full)
    worker.run_next()
    assert not worker.run_next()
    [wait] = rows(store, "claude_waits")
    assert wait["step"] == "idea"
    assert datetime.fromisoformat(wait["until"]) - until < timedelta(seconds=1)


# --- Older work ---


def old_entry(**changes) -> dict:
    used = {"conversations": 3, "turns": 9, "seconds": 120, "new": 500, "again": 70}
    used |= {"written": 40, "models": ["big"]} | changes
    return {"task": "ideas", "started": "2027-01-01T10:00:00+00:00", "usage": used}


def write_log(folder: Path, *entries: dict) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "skills.json").write_text(json.dumps(entries), encoding="utf-8")


def test_older_sums_are_brought_in_once(store: Store, tmp_path: Path) -> None:
    video = store.create_project("test", "Test", ["idea"])
    store.finish(store.start(video, "idea"), {})
    asked = store.ask_for_looks("world", video, {})
    nothing = {"task": "ideas", "started": "2027-01-01T10:00:00+00:00"}
    broken = old_entry(models=3)
    both = old_entry(models=["big", "small"])
    write_log(attempt_folder(tmp_path / "videos" / str(video), "idea", 1), nothing, broken, both)
    write_log(looks_folder(tmp_path, "world", asked), old_entry())
    assert usage_import.run(store, tmp_path) == 2
    assert usage_import.run(store, tmp_path) == 0
    first, second = rows(store, "claude_talks")
    assert (first["count"], first["ended"], first["step"]) == (3, "not_known", "idea")
    assert (second["step"], second["look_request_id"]) == ("looks", asked)
    models = rows(store, "claude_models")
    assert [(row["model"], row["fresh"], row["value"]) for row in models] == [
        ("", 500, None),  # nobody knows which of the two used what
        ("big", 500, None),
    ]


def test_reading_the_notes_of_the_owner_counts_too(store: Store, tmp_path: Path) -> None:
    class Teacher:
        def ask(self, *_args) -> dict:
            use_claude()
            return {"lessons": []}

    video = store.create_project("test", "Test", ["script"])
    attempt = store.start(video, "script")
    store.finish(attempt, {})
    store.approve(video, "script", attempt, note="Shorter lines, please")
    learn(store, Teacher())
    [talk] = rows(store, "claude_talks")
    assert (talk["project_id"], talk["step"], talk["task"]) == (video, "lessons", "lessons")
