import json
import os
import sys
import time
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from shorts_studio import claude_code, usage
from shorts_studio.claude_code import ClaudeCode, ClaudeError, check, clean_environment
from shorts_studio.database import open_database
from shorts_studio.fakes import fake_modules
from shorts_studio.modules import Paused, PlanLimit
from shorts_studio.store import Store
from shorts_studio.worker import Worker

FAKE = Path(__file__).parent / "fake_claude.py"
# On Windows, the python.exe of a virtual environment starts a second program, which would
# stay alive when the first one is stopped.
PYTHON = getattr(sys, "_base_executable", sys.executable)

PLAN_LOGIN = {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty"}
SCHEMA = {"type": "object", "properties": {"title": {"type": "string"}}}


def start(**changes) -> dict:
    event = {"type": "system", "subtype": "init", "apiKeySource": "none"}
    return event | {"mcp_servers": [], "tools": ["StructuredOutput"]} | changes


def result(**changes) -> dict:
    event = {"type": "result", "subtype": "success", "is_error": False, "result": ""}
    return event | {"structured_output": {"title": "Pompeii"}} | changes


def limit(**info) -> dict:
    return {"type": "rate_limit_event", "rate_limit_info": info}


class Fake:
    """A ClaudeCode that runs the pretend program."""

    def __init__(self, folder: Path):
        self.folder = folder
        folder.mkdir()
        self.claude = ClaudeCode([PYTHON, str(FAKE), str(folder)], folder / "settings")
        self.will(start(), result())

    def will(self, *events, status=PLAN_LOGIN) -> None:
        plan = {"status": status, "events": events}
        (self.folder / "plan.json").write_text(json.dumps(plan), encoding="utf-8")

    def ask(self, *tools: str):
        return self.claude.ask("Find a story", SCHEMA, tools)

    @property
    def questions(self) -> list[dict]:
        path = self.folder / "calls.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        return [call for call in map(json.loads, lines) if call["prompt"] is not None]


@pytest.fixture
def fake(tmp_path: Path) -> Fake:
    return Fake(tmp_path / "fake")


# --- Asking ---


def test_the_3d_work_has_no_time_limit_and_says_what_it_opens(fake: Fake, tmp_path: Path) -> None:
    tools = [*claude_code.WORK_TOOLS, "StructuredOutput"]
    read = {"type": "tool_use", "name": "Read", "input": {"file_path": "skills/x/SKILL.md"}}
    write = {"type": "tool_use", "name": "Write", "input": {"file_path": "skills/y/z"}}
    said = {"type": "assistant", "message": {"content": [read, write, {"type": "text"}]}}
    fake.will(start(tools=tools), said, {"type": "assistant", "message": "?"}, result())
    fake.claude._seconds = 0  # the limit of a question
    opened = []
    assert fake.claude.work(tmp_path, "Build", SCHEMA, opened.append) == {"title": "Pompeii"}
    assert opened == ["skills/x/SKILL.md"]


def test_answer_in_the_wanted_format(fake: Fake) -> None:
    assert fake.ask() == {"title": "Pompeii"}


def test_prompt_with_special_characters_arrives_unchanged(fake: Fake) -> None:
    prompt = 'Vésuve "79" %PATH% & | > $HOME\nÉruption 🌋 ' + "x" * 100_000
    fake.claude.ask(prompt, SCHEMA)
    [call] = fake.questions
    assert call["prompt"] == prompt
    assert not any("Vésuve" in argument for argument in call["arguments"])


def test_each_question_starts_in_an_empty_folder(fake: Fake) -> None:
    fake.ask()
    assert fake.questions[0]["files"] == []


def test_only_the_wanted_tools_are_allowed(fake: Fake) -> None:
    fake.will(start(tools=["StructuredOutput", "WebFetch", "WebSearch"]), result())
    fake.ask("WebSearch", "WebFetch")
    arguments = fake.questions[0]["arguments"]
    assert "--tools=WebSearch,WebFetch" in arguments
    assert "--allowedTools=WebSearch,WebFetch" in arguments
    fake.will(start(), result())
    fake.ask()
    assert "--tools=" in fake.questions[1]["arguments"]


def test_isolation_options_are_always_there(fake: Fake) -> None:
    fake.ask()
    arguments = fake.questions[0]["arguments"]
    for option in ("--safe-mode", "--setting-sources=", "--strict-mcp-config"):
        assert option in arguments
    assert "--disallowedTools=mcp__*" in arguments
    assert "--bare" not in arguments


def test_what_claude_used_is_noted(fake: Fake) -> None:
    told = {"input_tokens": 10, "cache_creation_input_tokens": 200, "output_tokens": 30}
    told |= {"cache_read_input_tokens": 4000, "service_tier": "standard"}
    fake.will(
        start(),
        result(usage=told, modelUsage={"a-model": {}}, num_turns=2, duration_ms=61_000),
    )
    with usage.collect() as used:
        fake.ask()
        fake.ask()
    total = usage.add_up(used)
    assert (total["new"], total["again"], total["written"]) == (420, 8000, 60)
    assert (total["conversations"], total["turns"], total["seconds"]) == (2, 4, 122)
    assert usage.describe(total) == (
        "Claude: 420 tokens read, 60 written, 8,000 read again at a lower cost."
        " 2 conversations, 2 min, with a-model"
    )


@pytest.mark.parametrize("told", [{}, {"usage": 3, "modelUsage": []}, {"num_turns": "many"}])
def test_an_answer_without_its_usage_still_counts(fake: Fake, told: dict) -> None:
    fake.will(start(), result(**told))
    with usage.collect() as used:
        assert fake.ask() == {"title": "Pompeii"}
    assert usage.describe(usage.add_up(used)) == ""


def test_what_a_failed_question_used_is_noted_too(fake: Fake) -> None:
    fake.will(start(), result(is_error=True, result="Bad", usage={"output_tokens": 5}))
    with usage.collect() as used, pytest.raises(ClaudeError):
        fake.ask()
    assert used[0]["written"] == 5


def test_only_simple_work_gets_the_lighter_model(fake: Fake) -> None:
    fake.ask()
    with usage.light():
        fake.ask()
    fake.ask()
    asked = [[a for a in q["arguments"] if "--model" in a] for q in fake.questions]
    assert asked == [[], [f"--model={claude_code.LIGHT_MODEL}"], []]


# --- Never a paid key ---


def test_command_receives_no_key(fake: Fake, monkeypatch: pytest.MonkeyPatch) -> None:
    secrets = {
        "ANTHROPIC_API_KEY": "key",
        "ANTHROPIC_AUTH_TOKEN": "key",
        "ANTHROPIC_BASE_URL": "http://127.0.0.1:9",
        "ANTHROPIC_PROFILE": "work",
        "CLAUDE_CODE_USE_BEDROCK": "1",
        "CLAUDE_CODE_OAUTH_TOKEN": "key",
        "SOMETHING_NEW": "key",
    }
    for name, value in secrets.items():
        monkeypatch.setenv(name, value)
    fake.ask()
    received = fake.questions[0]["environment"]
    assert not set(secrets) & set(received)
    assert received["CLAUDE_CONFIG_DIR"] == str(fake.folder / "settings")


def test_windows_variables_are_kept_in_any_case(tmp_path: Path) -> None:
    kept = clean_environment(tmp_path, {"SystemRoot": r"C:\Windows", "Path": "x", "Key": "y"})
    assert kept["SystemRoot"] == r"C:\Windows"
    assert "Path" in kept
    assert "Key" not in kept


@pytest.mark.parametrize(
    ("status", "problem"),
    [
        ({"loggedIn": False, "authMethod": "none"}, "Not signed in"),
        (PLAN_LOGIN | {"authMethod": "api_key"}, "could cost money"),
        (PLAN_LOGIN | {"authMethod": "api_key_helper"}, "could cost money"),
        (PLAN_LOGIN | {"authMethod": "oauth_token"}, "could cost money"),
        (PLAN_LOGIN | {"apiProvider": "bedrock"}, "could cost money"),
        ({"loggedIn": True}, "could cost money"),
    ],
)
def test_nothing_is_asked_without_the_plan_login(fake: Fake, status, problem) -> None:
    fake.will(start(), result(), status=status)
    with pytest.raises(ClaudeError, match=problem):
        fake.ask()
    assert fake.questions == []


@pytest.mark.parametrize(
    ("event", "problem"),
    [
        (start(apiKeySource="ANTHROPIC_API_KEY"), "paid key"),
        (start(apiKeySource=None), "paid key"),
        (start(mcp_servers=[{"name": "Gmail"}]), "connectors: Gmail"),
        (start(tools=["StructuredOutput", "Bash"]), "unexpected tools: Bash"),
    ],
)
def test_run_that_is_not_isolated_is_stopped(fake: Fake, event, problem) -> None:
    fake.will(event, "wait", result())
    began = time.monotonic()
    with pytest.raises(ClaudeError, match=problem):
        fake.ask()
    assert time.monotonic() - began < 30  # stopped at once, not after the wait


def test_answer_without_a_start_event_is_refused(fake: Fake) -> None:
    fake.will(result())
    with pytest.raises(ClaudeError, match="did not say which login"):
        fake.ask()


# --- Problems ---


@pytest.mark.parametrize(
    ("events", "problem"),
    [
        ([start()], "without an answer"),
        ([start(), result(structured_output=None)], "expected format"),
        ([start(), result(is_error=True, result="Overloaded")], "Overloaded"),
        ([start(), {"type": "result", "subtype": "error_max_turns"}], "error_max_turns"),
        ([start(), result(is_error=True, api_error="no_credential")], "Not signed in"),
        (["Warning: not an event", "[1]", start(), result(is_error=True)], "Claude stopped"),
    ],
)
def test_problems_are_explained(fake: Fake, events, problem) -> None:
    fake.will(*events)
    with pytest.raises(ClaudeError, match=problem):
        fake.ask()


def test_claude_that_takes_too_long_is_stopped(fake: Fake) -> None:
    fake.will(start(), "wait")
    fake.claude._seconds = 2
    with pytest.raises(ClaudeError, match="did not finish"):
        fake.ask()


def test_missing_program(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ClaudeError, match="could not start"):
        ClaudeCode([str(tmp_path / "nothing")], tmp_path).check_login()
    monkeypatch.setattr(claude_code.shutil, "which", lambda _: None)
    monkeypatch.setattr(claude_code.Path, "home", lambda: tmp_path)
    with pytest.raises(ClaudeError, match="Install it"):
        ClaudeCode(folder=tmp_path).check_login()


# --- Limits of the plan ---


def soon() -> float:
    return (datetime.now(UTC) + timedelta(hours=2)).timestamp()


def test_reached_limit_waits_until_the_reset(fake: Fake) -> None:
    reset = soon()
    refused = result(is_error=True, api_error="rate_limit", structured_output=None)
    fake.will(start(), limit(status="rejected", resetsAt=reset), refused)
    for _ in range(2):
        with pytest.raises(PlanLimit, match="limit is reached") as error:
            fake.ask()
        assert error.value.until.timestamp() == pytest.approx(reset)
    assert len(fake.questions) == 1  # Claude is not asked again before the reset


def test_limit_without_a_time_waits_half_an_hour(fake: Fake) -> None:
    fake.will(start(), result(is_error=True, api_error="rate_limit"))
    with pytest.raises(PlanLimit) as error:
        fake.ask()
    wait = error.value.until - datetime.now(UTC)
    assert timedelta(minutes=28) < wait < timedelta(minutes=32)


@pytest.mark.parametrize("code", [None, "unknown", "invalid_request"])
def test_a_limit_reached_during_a_long_work_is_known_by_its_words(fake: Fake, code) -> None:
    # Seen for real: a look was marked as failed, when Claude only had to wait
    words = "You've hit your 5-hour limit · resets 9:50pm (Europe/Paris)"
    fake.will(start(), result(is_error=True, api_error=code, result=words))
    with pytest.raises(PlanLimit, match="limit is reached"):
        fake.ask()


def test_another_problem_about_a_limit_is_not_the_limit_of_the_plan(fake: Fake) -> None:
    fake.will(start(), result(is_error=True, api_error="unknown", result="Prompt over the limit"))
    with pytest.raises(ClaudeError, match="over the limit"):
        fake.ask()


def test_app_pauses_before_usage_credits_are_spent(fake: Fake) -> None:
    warning = limit(status="allowed_warning", overageEnabled=True, resetsAt=soon())
    fake.will(start(), warning, result())
    assert fake.ask() == {"title": "Pompeii"}  # this answer was still in the plan
    with pytest.raises(PlanLimit, match="could cost money"):
        fake.ask()
    assert len(fake.questions) == 1


def test_warning_with_credits_off_does_not_pause(fake: Fake) -> None:
    warning = limit(status="allowed_warning", overageEnabled=False, resetsAt=soon())
    fake.will(start(), warning, result())
    fake.ask()
    fake.ask()
    assert len(fake.questions) == 2


def test_claude_is_asked_again_after_the_reset(fake: Fake) -> None:
    fake.will(start(), result(is_error=True, api_error="rate_limit"))
    with pytest.raises(PlanLimit):
        fake.ask()
    fake.claude._pause.until = datetime.now(UTC)
    fake.will(start(), result())
    assert fake.ask() == {"title": "Pompeii"}


def test_step_waits_for_the_plan_while_others_go_on(tmp_path: Path) -> None:
    steps = ["idea", "render", "final_approval"]
    reached = [True]

    def idea(job):
        if reached[0]:
            raise PlanLimit("Your Claude plan's limit is reached")
        return {}

    with closing(open_database(tmp_path / "studio.db")) as connection:
        store = Store(connection)
        functions = {"idea": idea, "render": lambda job: {}}
        worker = Worker(store, functions, fake_modules(), tmp_path)
        waiting = store.create_project("test", "Waiting", steps)
        other = store.create_project("test", "Other", ["render"])
        assert worker.run_next()
        assert store.step(waiting, "idea").state == "waiting"
        assert "limit is reached" in store.attempts(waiting, "idea")[-1].error
        assert worker.run_next()
        assert store.step(other, "render").finished
        assert not worker.run_next()
        assert len(store.attempts(waiting, "idea")) == 1

        reached[0] = False
        worker._paused["idea"] = datetime.now(UTC)  # the reset time has come
        assert worker.run_next()
        assert store.step(waiting, "idea").state == "needs_approval"


# --- The check on the owner's computer ---


def test_check_plants_traps_and_removes_them(fake: Fake, monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "the owner's own")
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    fake.will(start(), result(structured_output={"word": "ready"}))
    shown: list[str] = []
    assert check(fake.claude, shown.append)
    assert "Claude answered: ready" in shown
    [call] = fake.questions
    assert call["files"] == [".claude", ".mcp.json"]
    assert "ANTHROPIC_API_KEY" not in call["environment"]
    assert os.environ["ANTHROPIC_API_KEY"] == "the owner's own"
    assert "ANTHROPIC_AUTH_TOKEN" not in os.environ


def test_check_reports_a_trap_that_worked(fake: Fake) -> None:
    fake.will(start(apiKeySource="apiKeyHelper"), result())
    shown: list[str] = []
    assert not check(fake.claude, shown.append)
    assert "paid key" in shown[-1]


# --- The 3D work, which may run commands ---


def test_the_3d_work_may_run_commands_but_not_read_the_web(fake: Fake, tmp_path: Path) -> None:
    folder = tmp_path / "scenes"
    folder.mkdir()
    (folder / "scene.py").touch()
    tools = [*claude_code.WORK_TOOLS, "StructuredOutput"]
    fake.will(start(tools=tools), result())
    assert fake.claude.work(folder, "Improve it", SCHEMA) == {"title": "Pompeii"}
    [call] = fake.questions
    assert call["files"] == ["scene.py"]
    assert f"--allowedTools={','.join(claude_code.WORK_TOOLS)}" in call["arguments"]
    assert "--safe-mode" in call["arguments"]
    assert not {"WebFetch", "WebSearch"} & set(claude_code.WORK_TOOLS)


def test_a_question_never_gets_commands(fake: Fake) -> None:
    fake.will(start(tools=["StructuredOutput", claude_code.SHELL]), result())
    with pytest.raises(ClaudeError, match="unexpected tools"):
        fake.ask()


def test_the_art_director_can_only_read(fake: Fake, tmp_path: Path) -> None:
    (tmp_path / "frame.png").touch()
    fake.will(start(tools=["Read", "StructuredOutput"]), result())
    assert fake.claude.look(tmp_path, "Look at it", SCHEMA) == {"title": "Pompeii"}
    [call] = fake.questions
    assert "frame.png" in call["files"]
    assert "--tools=Read" in call["arguments"]
    fake.will(start(tools=["Read", claude_code.SHELL]), result())
    with pytest.raises(ClaudeError, match="unexpected tools"):
        fake.claude.look(tmp_path, "Look at it", SCHEMA)


def test_the_3d_work_never_uses_a_paid_key(fake: Fake, tmp_path: Path) -> None:
    fake.will(start(apiKeySource="ANTHROPIC_API_KEY"), result())
    with pytest.raises(ClaudeError, match="paid key"):
        fake.claude.work(tmp_path, "Improve it", SCHEMA)


def test_closing_the_app_stops_the_3d_work_at_once(fake: Fake, tmp_path: Path) -> None:
    fake.will(start(), "wait", result())
    fake.claude.stop()
    started = time.monotonic()
    with pytest.raises(Paused):
        fake.claude.work(tmp_path, "Improve it", SCHEMA)
    assert time.monotonic() - started < 30
