"""The conversations with Claude, beside the page of a video. Claude is always fake."""

import json
import sys
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from shorts_studio import chat
from shorts_studio.claude_code import ClaudeCode, ClaudeError
from shorts_studio.dashboard.app import create_app
from shorts_studio.database import open_database
from shorts_studio.demo import FUNCTIONS, add_demo_video, demo_modules
from shorts_studio.store import Store
from shorts_studio.worker import Worker

ADDRESS = "127.0.0.1:8420"
PYTHON = getattr(sys, "_base_executable", sys.executable)
LOGIN = {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty"}
START = {"type": "system", "subtype": "init", "apiKeySource": "none", "mcp_servers": []}


@pytest.fixture(autouse=True)
def forget_the_folder() -> Iterator[None]:
    yield
    chat.save_in(None)


def said(*parts: dict, kind: str = "assistant") -> dict:
    return {"type": kind, "message": {"content": list(parts)}}


def tool(name: str, **given) -> dict:
    return {"type": "tool_use", "name": name, "input": given}


def kinds(folder: Path) -> list[tuple[str, str]]:
    return [(message["kind"], message["text"]) for message in chat.read(folder)[0]]


# --- Keeping them ---


def ask(folder: Path, *events) -> object:
    fake = folder / "fake"
    fake.mkdir()
    plan = {"status": LOGIN, "events": [START | {"tools": ["StructuredOutput"]}, *events]}
    (fake / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    script = str(Path(__file__).parent / "fake_claude.py")
    claude = ClaudeCode([PYTHON, script, str(fake)], fake / "settings")
    chat.save_in(folder)
    with chat.about("Writes the script"):
        return claude.ask("Écris <this>", {"type": "object"})


def test_the_whole_conversation_is_kept(tmp_path: Path) -> None:
    done = {"type": "result", "subtype": "success", "structured_output": {"title": "Pompéi"}}
    ask(
        tmp_path,
        said({"type": "thinking", "thinking": "Hmm"}, {"type": "text", "text": "I look."}),
        said(tool("Read", file_path="a.png"), tool("StructuredOutput", title="Pompéi")),
        said({"type": "tool_result", "content": [{"type": "image"}]}, kind="user"),
        done,
    )
    assert kinds(tmp_path) == [
        ("start", "Writes the script"),
        ("question", "Écris <this>"),
        ("thinking", "Hmm"),
        ("text", "I look."),
        ("tool", "a.png"),
        ("result", "(a picture)"),
        ("answer", '{\n  "title": "Pompéi"\n}'),
    ]


def test_a_problem_is_shown_too(tmp_path: Path) -> None:
    with pytest.raises(ClaudeError):
        ask(tmp_path, {"type": "result", "subtype": "error", "is_error": True, "result": "Oops"})
    assert kinds(tmp_path)[-1] == ("stopped", "Claude stopped: Oops")


def test_a_chat_that_cannot_be_saved_stops_nothing(tmp_path: Path) -> None:
    chat.save_in(tmp_path / "missing")
    chat.Talk("Question").answer({})
    chat.save_in(None)
    chat.Talk("Question").answer({})
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "event", [{}, {"message": 3}, {"message": {"content": "x"}}, said("x"), said({"type": "text"})]
)
def test_unknown_events_are_ignored(tmp_path: Path, event) -> None:
    chat.save_in(tmp_path)
    chat.Talk("Question").event(event)
    assert len(kinds(tmp_path)) == 2


def test_long_messages_are_cut(tmp_path: Path) -> None:
    chat.save_in(tmp_path)
    talk = chat.Talk("x" * (chat.LONGEST + 1234))
    talk.event(said({"type": "tool_result", "content": "y" * 10_000}, kind="user"))
    question, result = chat.read(tmp_path)[0][1:]
    assert question["text"].endswith("(1,234 more characters are not shown)")
    assert len(result["text"]) < chat.LONGEST_RESULT + 100


# --- Reading them ---


def test_the_page_gets_only_what_is_new(tmp_path: Path) -> None:
    chat.save_in(tmp_path)
    talk = chat.Talk("One")
    first, position, _ = chat.read(tmp_path)
    assert len(first) == 2
    assert chat.read(tmp_path, position) == ([], position, 0)
    talk.answer("Two")
    with (tmp_path / chat.FILE).open("ab") as file:
        file.write(b'{"kind": "text", "te')  # still being written
    news, later, _ = chat.read(tmp_path, position)
    assert [message["kind"] for message in news] == ["answer"]
    assert chat.read(tmp_path, later)[0] == []


def test_a_long_chat_starts_with_its_newest_messages(tmp_path: Path) -> None:
    chat.save_in(tmp_path)
    talk = chat.Talk("Question")
    for number in range(chat.MOST + 50):
        talk.answer(number)
    messages, position, skipped = chat.read(tmp_path)
    assert (len(messages), skipped) == (chat.MOST, 52)
    assert messages[-1]["text"] == str(chat.MOST + 49)
    assert chat.read(tmp_path, position)[0] == []
    found, position = [], 0
    while part := chat.read(tmp_path, position):
        if not part[0]:
            break
        found += part[0]
        position = part[1]
    assert len(found) == chat.MOST + 52  # in parts, and nothing is lost


# --- The panel ---


@pytest.fixture
def store(tmp_path: Path) -> Iterator[Store]:
    with closing(open_database(tmp_path / "studio.db")) as connection:
        yield Store(connection)


@pytest.fixture
def browser(store: Store, tmp_path: Path) -> Iterator[TestClient]:
    app = create_app(tmp_path / "studio.db", ADDRESS, {}, lambda: True)
    with TestClient(app, base_url=f"http://{ADDRESS}") as client:
        yield client


def test_the_panel_follows_the_newest_step(store, browser, tmp_path) -> None:
    video = add_demo_video(store)
    address = f"/videos/{video}/chat"
    assert browser.get(address).json()["messages"] == []
    worker = Worker(store, FUNCTIONS, demo_modules(), tmp_path)
    worker.run_next()
    first = browser.get(address).json()
    assert first["at"] == "market_study/1"
    assert first["running"] is False
    worker.run_next()
    news = browser.get(address, params={"seen": first["at"], "after": first["next"]}).json()
    assert news["at"] == "universe/1"
    assert news["messages"][0]["kind"] == "start"  # another conversation, from its beginning
    assert [item["label"] for item in news["chats"]] == [
        "Universe, attempt 1",
        "Market study, attempt 1",
    ]
    old = browser.get(address, params={"at": first["at"]}).json()
    assert old["messages"] == first["messages"]
    page = browser.get(f"/videos/{video}").text
    assert 'id="chat-button"' in page
    assert 'id="claude-button"' not in page  # one button says the state and opens the chat
    assert 'id="chat-button"' not in browser.get("/").text


@pytest.mark.parametrize("at", ["idea/9", "../studio.db", "..", "idea/1/../../../2/idea/1"])
def test_only_conversations_of_the_video_are_shown(store, browser, tmp_path, at) -> None:
    for _ in range(2):
        video = add_demo_video(store)
        folder = tmp_path / "videos" / str(video) / "idea" / "1"
        folder.mkdir(parents=True)
        (folder / chat.FILE).write_text("{}\n", encoding="utf-8")
    assert browser.get("/videos/1/chat", params={"at": at}).status_code == 404
    assert browser.get("/videos/99/chat").status_code == 404
