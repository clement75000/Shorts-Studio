import json
import logging
import re
import time
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from library import CONCEPTS, NO_UNIVERSES, UNIVERSES
from starlette.testclient import TestClient

from shorts_studio import dashboard, folders, storyboard
from shorts_studio.claude_code import ClaudeError
from shorts_studio.concepts import load_concepts
from shorts_studio.dashboard.app import LABELS, LESSON_GROUPS, create_app
from shorts_studio.dashboard.run import hide_closed_connections, worker_thread
from shorts_studio.database import open_database
from shorts_studio.demo import FUNCTIONS, add_demo_video, demo_modules
from shorts_studio.steps import CONCEPT_STEPS, STEPS
from shorts_studio.store import Store
from shorts_studio.universe import load_universe
from shorts_studio.worker import Worker

ADDRESS = "127.0.0.1:8420"
SITE = f"http://{ADDRESS}"
LAST_60, _ = load_concepts(CONCEPTS, NO_UNIVERSES)


def make_app(folder: Path, worker_is_on: bool = True, concepts=LAST_60, **options):
    database = folder / "studio.db"
    return create_app(database, ADDRESS, concepts, lambda: worker_is_on, **options)


@pytest.fixture
def store(tmp_path: Path) -> Iterator[Store]:
    with closing(open_database(tmp_path / "studio.db")) as connection:
        yield Store(connection)


@pytest.fixture
def worker(store: Store, tmp_path: Path) -> Worker:
    return Worker(store, FUNCTIONS, demo_modules(), tmp_path)


@pytest.fixture
def app(tmp_path: Path):
    return make_app(tmp_path)


@pytest.fixture
def browser(app) -> Iterator[TestClient]:
    with TestClient(app, base_url=SITE) as client:
        yield client


def token(browser: TestClient) -> str:
    return re.search(r'name="form_token" value="([^"]+)"', browser.get("/").text)[1]


def click(browser: TestClient, path: str, **form):
    """Sends a form as the owner's browser does."""
    form["form_token"] = token(browser)
    return browser.post(path, data=form, headers={"Origin": SITE})


def run_until_needed(worker: Worker) -> None:
    """Runs until the owner is needed. The pretend universe is approved, it has its own test."""
    store = worker._store
    while worker.run_next() or _approve_universes(store):
        pass


def _approve_universes(store: Store) -> bool:
    waiting = [p.id for p in store.projects() if store.current_step(p.id)]
    waiting = [
        video
        for video in waiting
        if store.current_step(video).name == "universe"
        and store.current_step(video).state == "needs_approval"
    ]
    for video in waiting:
        store.approve(video, "universe", store.attempt_to_approve(video, "universe").id)
    return bool(waiting)


# --- Pages and buttons ---


def test_facts_are_shown_with_their_sources(store, worker, browser) -> None:
    video = add_demo_video(store)
    run_until_needed(worker)
    store.approve(video, "idea", store.attempt_to_approve(video, "idea").id, choice=0)
    run_until_needed(worker)
    page = browser.get(f"/videos/{video}").text
    assert "The video must say: “according to legend”" in page
    assert 'href="https://example.com/" target="_blank" rel="noopener noreferrer"' in page
    assert "Unproven" in page


def test_owner_confirms_a_fact_by_hand(store, worker, browser) -> None:
    video = add_demo_video(store)
    run_until_needed(worker)
    store.approve(video, "idea", store.attempt_to_approve(video, "idea").id, choice=0)
    run_until_needed(worker)
    attempt = store.attempts(video, "fact_check")[-1].id
    path = f"/videos/{video}/fact_check/confirm"
    page = browser.get(f"/videos/{video}").text
    assert page.count("Confirm this fact") == 1  # only for the unproven one
    good = {"attempt": attempt, "claim": 3, "note": "Smith, page 12"}
    for wrong in ({"claim": 1}, {"claim": 0}, {"claim": 9}, {"note": " "}, {"attempt": 1}):
        assert click(browser, path, **(good | wrong)).status_code == 409, wrong
    assert store.facts_by_hand(video) == {}
    page = click(browser, path, **good).text
    assert "Confirmed by you" in page
    assert "Smith, page 12" in page
    assert store.facts_by_hand(video) == {3: "Smith, page 12"}
    store.retry(video, "fact_check")
    run_until_needed(worker)
    assert store.facts_by_hand(video) == {}  # a new fact check starts afresh


def test_script_is_shown_with_its_proof(store, worker, browser) -> None:
    video = add_demo_video(store)
    run_until_needed(worker)
    store.approve(video, "idea", store.attempt_to_approve(video, "idea").id, choice=0)
    run_until_needed(worker)
    page = browser.get(f"/videos/{video}").text
    assert "Please check: A pretend warning." in page
    assert "Not a fact</span> It is only a question." in page
    assert "about 7 seconds" in page


def test_step_that_is_not_built_is_not_a_failure(tmp_path, store) -> None:
    add_demo_video(store)
    app = make_app(tmp_path, built=["idea"])
    with TestClient(app, base_url=SITE) as browser:
        page = browser.get("/videos/1").text
    assert "Market study: not built yet" in page
    assert "Run again" not in page


def test_every_step_has_a_name() -> None:
    assert list(LABELS) == [step.name for step in STEPS]


def test_empty_list_says_what_to_do(browser: TestClient) -> None:
    page = browser.get("/").text
    assert "No videos yet" in page
    assert "Last 60 Seconds" in page
    assert "Demo:" not in page


def test_demo_and_broken_concepts_are_announced(tmp_path: Path) -> None:
    app = make_app(tmp_path, demo=True, concepts={}, problems=["race/concept.toml: a mistake"])
    with TestClient(app, base_url=SITE) as browser:
        page = browser.get("/").text
    assert "Demo:" in page
    assert "race/concept.toml: a mistake" in page
    assert "Find stories" not in page


def test_theme_starts_a_video(store, browser) -> None:
    answer = click(browser, "/videos", concept="last_60_seconds", theme="  ancient \n Rome ")
    assert answer.url.path == "/videos/1"
    [project] = store.projects()
    assert (project.concept, project.theme) == ("last_60_seconds", "ancient Rome")
    assert store.next_job() == (1, "market_study")


@pytest.mark.parametrize(
    ("theme", "title"),
    [
        (
            "Ancient Rome: a very short video of 15 to 18 seconds, 3 or 4 shots",
            "Ancient Rome: a very short video of 15 to 18 seconds, 3 or…",
        ),
        ("x" * 200, "x" * 59 + "…"),
    ],
)
def test_a_long_theme_gets_a_short_title(store, browser, theme, title) -> None:
    page = click(browser, "/videos", concept="last_60_seconds", theme=theme).text
    [project] = store.projects()
    assert (project.title, project.theme) == (title, theme)
    assert f"<h1>{title}</h1>" in page
    assert f"Theme: {theme}." in page  # nothing is lost


@pytest.mark.parametrize(
    ("concept", "theme"),
    [("last_60_seconds", " "), ("last_60_seconds", "x" * 201), ("nothing", "Rome")],
)
def test_wrong_theme_or_concept_is_refused(store, browser, concept, theme) -> None:
    assert click(browser, "/videos", concept=concept, theme=theme).status_code == 409
    assert store.projects() == []


def test_owner_chooses_one_of_the_ideas(store, worker, browser) -> None:
    video = add_demo_video(store)
    run_until_needed(worker)
    page = browser.get(f"/videos/{video}").text
    assert page.index("Pretend idea 1") < page.index("Pretend idea 2")
    assert "facts are checked after you choose" in page
    attempt = store.attempt_to_approve(video, "idea").id
    path = f"/videos/{video}/idea/approve"
    for wrong in ({}, {"choice": 3}, {"choice": -1}):
        assert click(browser, path, attempt=attempt, **wrong).status_code == 409
    assert store.step(video, "idea").state == "needs_approval"
    page = click(browser, path, attempt=attempt, choice=1).text
    assert "Pretend idea 2</h1>" in page
    assert store.choices(video) == {"idea": 1}
    assert store.project(video).title == "Pretend idea 2"


def test_videos_that_need_the_owner_come_first(store, worker, browser) -> None:
    add_demo_video(store, "Waiting for the owner")
    run_until_needed(worker)
    add_demo_video(store, "Just added")
    page = browser.get("/").text
    assert page.index("Waiting for the owner") < page.index("Just added")
    assert "Idea: needs you" in page
    assert "Market study: next in line" in page


def test_whole_video_can_be_approved_and_published(store, worker, tmp_path) -> None:
    with TestClient(make_app(tmp_path, demo=True), base_url=SITE) as browser:
        approve_everything(store, worker, browser)


def approve_everything(store: Store, worker: Worker, browser: TestClient) -> None:
    video = add_demo_video(store)
    for step in ("idea", "script", "storyboard", "preview", "final_approval", "publish"):
        run_until_needed(worker)
        attempt = store.attempt_to_approve(video, step).id
        choice = {"choice": 0} if step == "idea" else {}
        answer = click(browser, f"/videos/{video}/{step}/approve", attempt=attempt, **choice)
        assert answer.url.path == f"/videos/{video}"
        assert answer.status_code == 200
    run_until_needed(worker)
    assert "This video is finished" in browser.get(f"/videos/{video}").text


@pytest.mark.parametrize("step", ["idea", "script"])
def test_a_refusal_needs_a_reason_and_starts_again_at_once(store, worker, browser, step) -> None:
    video = add_demo_video(store)
    run_until_needed(worker)
    attempt = store.attempt_to_approve(video, "idea").id
    if step == "script":
        store.approve(video, "idea", attempt, choice=0)
        run_until_needed(worker)
        attempt = store.attempt_to_approve(video, step).id
    path = f"/videos/{video}/{step}"
    assert click(browser, f"{path}/refuse", attempt=attempt, note=" ").status_code == 409
    page = click(browser, f"{path}/refuse", attempt=attempt, note="Shorter <please>").text
    assert f"{step.capitalize()}: next in line" in page
    assert "You asked for: Shorter &lt;please&gt;" in page
    run_until_needed(worker)
    assert store.attempt_to_approve(video, step).number == 2


def test_a_video_shows_its_first_shot_as_a_poster(store, worker, browser, tmp_path) -> None:
    video = add_demo_video(store)
    assert "/still" not in browser.get("/").text
    assert browser.get(f"/videos/{video}/still").status_code == 404
    pictures = {"before-0": b"old", "shot-02": b"second", "shot-01": b"first"}
    for name, data in pictures.items():
        (tmp_path / f"{name}.png").write_bytes(data)
    run_until_needed(worker)
    store.approve(video, "idea", store.attempt_to_approve(video, "idea").id, choice=0)
    run_until_needed(worker)
    store.approve(video, "script", store.attempt_to_approve(video, "script").id)
    run_until_needed(worker)
    [board] = store.attempts(video, "storyboard")
    folder = tmp_path / "videos" / str(video) / "storyboard" / str(board.number)
    folder.mkdir(parents=True, exist_ok=True)
    places = {name: str(tmp_path / f"{name}.png") for name in pictures}
    (folder / storyboard.FILE).write_text(json.dumps(places), encoding="utf-8")
    assert f"/videos/{video}/still" in browser.get("/").text
    assert browser.get(f"/videos/{video}/still").content == b"first"


def test_videos_are_sorted_by_who_has_to_act(store, worker, browser) -> None:
    add_demo_video(store, "Asks the owner")
    run_until_needed(worker)
    add_demo_video(store, "Goes on alone")
    page = browser.get("/").text
    panels = ['<section id="waiting"', '<section id="production"', '<section id="finished"']
    order = [panels[0], "Asks the owner", panels[1], "Goes on alone", panels[2], "No video is"]
    assert sorted(order, key=page.index) == order


def test_the_first_tab_with_videos_opens(store, browser) -> None:
    add_demo_video(store)
    [tab] = re.findall(r'<a role="tab"[^>]* data-first>', browser.get("/").text)
    assert 'href="#production"' in tab


def panels(page: str) -> dict[str, str]:
    """What each tab of a video's page shows."""
    parts = re.split(r'<section id="([^"]+)" role="tabpanel"', page)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def first_tab(page: str) -> str:
    [tab] = re.findall(r'<a role="tab" id="tab-([^"]+)"[^>]* data-first', page)
    return tab


def test_every_step_is_a_tab_and_the_current_one_opens(store, worker, browser) -> None:
    video = add_demo_video(store)
    run_until_needed(worker)
    page = browser.get(f"/videos/{video}").text
    shown = panels(page)
    assert list(shown) == [*(f"step-{name}" for name in CONCEPT_STEPS), "skills"]
    assert re.findall(r'role="tab" id="tab-([^"]+)"', page) == list(shown)
    assert first_tab(page) == "step-idea"
    assert [name for name, text in shown.items() if 'id="decision"' in text] == ["step-idea"]
    assert "This step has not run yet" in shown["step-script"]


def test_a_finished_video_opens_its_last_step(store, worker, browser) -> None:
    video = add_demo_video(store)
    for step in ("idea", "script", "storyboard", "preview", "final_approval", "publish"):
        run_until_needed(worker)
        store.approve(video, step, store.attempt_to_approve(video, step).id)
    run_until_needed(worker)
    page = browser.get(f"/videos/{video}").text
    assert first_tab(page) == "step-analytics"
    assert "This video is finished" in panels(page)["step-analytics"]


def test_only_earlier_attempts_of_a_step_are_folded(store, worker, browser) -> None:
    video = add_demo_video(store)
    run_until_needed(worker)
    store.retry(video, "market_study")
    run_until_needed(worker)
    shown = panels(browser.get(f"/videos/{video}").text)["step-market_study"]
    assert re.findall(r"<h3>(Attempt \d+)", shown) == ["Attempt 1"]
    assert shown.count("Demo topic") == 2  # the newest is on the page, and the older one folded


def test_every_step_and_lesson_has_an_icon(store, browser) -> None:
    video = add_demo_video(store)
    for step in LESSON_GROUPS:
        store.add_lesson("last_60_seconds", step, "A lesson")
    for path in ("/", f"/videos/{video}", "/lessons"):
        page = browser.get(path).text
        assert 'class="icon"' in page
        assert 'aria-hidden="true"></svg>' not in page  # an icon that does not exist


def test_old_page_cannot_approve_a_newer_result(store, worker, browser) -> None:
    video = add_demo_video(store)
    run_until_needed(worker)
    old = store.attempt_to_approve(video, "idea").id
    store.retry(video, "idea")
    run_until_needed(worker)
    answer = click(browser, f"/videos/{video}/idea/approve", attempt=old, choice=0)
    assert answer.status_code == 409
    assert "not the latest version" in answer.text


def test_error_and_unknown_upload_are_explained(store, worker, browser) -> None:
    video = add_demo_video(store)
    store.fail(store.start(video, "market_study"), "No answer from <Claude>")
    page = browser.get(f"/videos/{video}").text
    assert "Market study: failed" in page
    assert "No answer from &lt;Claude&gt;" in page

    store.retry(video, "market_study")
    for step in ("idea", "script", "storyboard", "preview", "final_approval", "publish"):
        run_until_needed(worker)
        store.approve(video, step, store.attempt_to_approve(video, step).id)
    store.lose_track(store.start(video, "publish", {"code": "SS-1234"}), "Connection lost")
    page = browser.get(f"/videos/{video}").text
    assert "already on YouTube?" in page
    assert "SS-1234" in page


@pytest.mark.parametrize("path", ["/videos/99", "/videos/abc", "/nothing", "/docs"])
def test_missing_pages(browser: TestClient, path: str) -> None:
    assert browser.get(path).status_code in (404, 422)


def test_stopped_worker_is_announced(tmp_path: Path) -> None:
    app = make_app(tmp_path, worker_is_on=False)
    with TestClient(app, base_url=SITE) as browser:
        assert "The worker has stopped" in browser.get("/").text


def _connection(browser: TestClient) -> dict[str, str]:
    deadline = time.monotonic() + 10
    while (found := browser.get("/connection").json())["state"] == "checking":
        assert time.monotonic() < deadline, "The check never ended"
        time.sleep(0.02)
    return found


def test_the_bar_says_if_claude_is_signed_in(tmp_path: Path) -> None:
    checks = []
    app = make_app(tmp_path, check_login=lambda: checks.append(1))
    with TestClient(app, base_url=SITE) as browser:
        assert _connection(browser)["label"] == "Claude connected"
        page = browser.get("/lessons").text
        assert re.search(r'id="claude-button"[^>]*data-state="connected"', page)
        assert re.search(r'id="server"[^>]*data-state="connected"', page)
    assert len(checks) == 1  # it starts Claude Code, so the answer is kept for a while


def test_the_bar_says_why_claude_is_not_connected(tmp_path: Path) -> None:
    def check_login() -> None:
        raise ClaudeError("Not signed in to Claude. Run: <this>")

    app = make_app(tmp_path, check_login=check_login)
    with TestClient(app, base_url=SITE) as browser:
        assert _connection(browser)["state"] == "problem"
        page = browser.get("/").text
    assert "Claude not connected" in page
    assert re.search(r'id="claude-button"[^>]*data-state="problem"', page)
    assert "Not signed in to Claude. Run: &lt;this&gt;" in page


def test_worker_runs_beside_the_dashboard(store, tmp_path) -> None:
    video = add_demo_video(store)
    with worker_thread(tmp_path, FUNCTIONS, demo_modules()) as thread:
        deadline = time.monotonic() + 10
        while store.step(video, "universe").state != "needs_approval":
            assert time.monotonic() < deadline, "The worker did nothing"
            time.sleep(0.02)
    assert not thread.is_alive()


# --- Lessons ---


def test_a_video_leads_to_its_universe(store, tmp_path) -> None:
    concept = LAST_60["last_60_seconds"]
    world = load_universe(UNIVERSES / "tiny-stories")
    video = store.create_project(concept.id, "Inventions", ("market_study", "idea"))
    concepts = {concept.id: replace(concept, universe=world)}
    with TestClient(make_app(tmp_path, concepts=concepts), base_url=SITE) as browser:
        link = 'href="/universes#universe-tiny-stories"'
        assert link in browser.get(f"/videos/{video}").text
        page = browser.get("/universes").text
        assert 'id="universe-tiny-stories"' in page
        for shown in ("The Garden Knows First", "Used by Last 60 Seconds", "Dib", "#F0765E"):
            assert shown in page
    with TestClient(make_app(tmp_path), base_url=SITE) as browser:  # no universe yet
        assert "/universes#" not in browser.get(f"/videos/{video}").text
        assert "No universe yet" in browser.get("/universes").text


def test_owner_reads_corrects_and_deletes_lessons(store, browser) -> None:
    assert "No lessons yet" in browser.get("/lessons").text
    answer = click(
        browser,
        "/lessons",
        concept="last_60_seconds",
        step="script",
        text=" Keep it  <b>short</b>",
    )
    assert "Keep it &lt;b&gt;short&lt;/b&gt;" in answer.text
    assert "Added by you" in answer.text
    [lesson] = store.lessons()
    click(browser, f"/lessons/{lesson.id}/change", text="Keep it very short")
    assert [lesson.text for lesson in store.lessons()] == ["Keep it very short"]
    click(browser, f"/lessons/{lesson.id}/delete")
    assert store.lessons() == []
    assert click(browser, f"/lessons/{lesson.id}/delete").status_code == 404


@pytest.mark.parametrize(
    ("step", "text"), [("script", " "), ("script", "x" * 301), ("app", "x"), ("publish", "x")]
)
def test_wrong_lessons_are_refused(store, browser, step, text) -> None:
    answer = click(browser, "/lessons", concept="last_60_seconds", step=step, text=text)
    assert answer.status_code == 409
    assert store.lessons() == []


def test_lessons_of_a_missing_concept_are_still_shown(store, browser) -> None:
    store.add_lesson("old_concept", "app", "Make people walk naturally")
    text = browser.get("/lessons").text
    assert "Make people walk naturally" in text
    assert "wait for a new version of the app" in text


def test_a_remark_can_come_with_an_approval(store, worker, browser) -> None:
    video = add_demo_video(store)
    run_until_needed(worker)
    attempt = store.attempts(video, "idea")[-1].id
    click(browser, f"/videos/{video}/idea/approve", attempt=attempt, choice=0, note=" Shorter ")
    assert [note.text for note in store.notes_to_learn()] == ["Shorter"]
    assert "1 of your notes is still to be read" in browser.get("/lessons").text


# --- Requests from other websites ---


@pytest.fixture
def actions(app, store, worker) -> list[str]:
    """Every address that changes something, for a video that waits for approval."""
    video = add_demo_video(store)
    run_until_needed(worker)
    store.add_lesson("last_60_seconds", "script", "Keep the ending for the end")
    paths = [route.path for route in app.app.routes if "POST" in getattr(route, "methods", ())]
    assert len(paths) == 22  # a new button must be covered here too
    known = {
        "{video}": str(video),
        "{step}": "idea",
        "{lesson}": "1",
        "{universe}": "last-60-seconds",
        "{number}": "1",
        "{look}": "close",
    }
    for name, value in known.items():
        paths = [path.replace(name, value) for path in paths]
    return paths


def everything(store: Store) -> list:
    videos = [(p, store.steps(p.id), store.attempts(p.id, "idea")) for p in store.projects()]
    return videos + store.lessons()


@pytest.mark.parametrize(
    "problem",
    ["other site", "no origin", "hidden origin", "no token", "wrong token", "no cookie", "json"],
)
def test_forged_requests_are_refused(browser, store, actions, problem) -> None:
    form = {"form_token": token(browser), "attempt": "2", "note": "Forged", "choice": "0"}
    form |= {"step": "script", "text": "Forged", "version": "1"}
    form |= {"claim": "3", "concept": "last_60_seconds", "theme": "Forged"}
    headers = {"Origin": SITE}
    send = {"data": form}
    match problem:
        case "other site":
            headers["Origin"] = "https://example.com"
        case "no origin":
            headers = {}
        case "hidden origin":
            headers["Origin"] = "null"
        case "no token":
            del form["form_token"]
        case "wrong token":
            form["form_token"] = "guess"  # noqa: S105 - a wrong token on purpose
        case "no cookie":
            browser.cookies.clear()
        case "json":
            send = {"json": form}
    before = everything(store)
    for path in actions:
        assert browser.post(path, headers=headers, **send).status_code == 403, path
    assert everything(store) == before


@pytest.mark.parametrize("host", ["evil.example", "localhost:8420", "127.0.0.1:9999"])
def test_other_names_for_this_computer_are_refused(app, host: str) -> None:
    with TestClient(app, base_url=f"http://{host}") as browser:
        answer = browser.get("/")
        assert answer.status_code == 403
        assert "form_token" not in answer.text


@pytest.mark.parametrize("method", ["PUT", "DELETE", "PATCH", "OPTIONS"])
def test_other_methods_are_refused(browser: TestClient, method: str) -> None:
    assert browser.request(method, "/", headers={"Origin": SITE}).status_code == 403


def test_opening_a_page_changes_nothing(browser, store, actions) -> None:
    before = everything(store)
    for path in actions:
        if path != "/lessons":  # this address is also a page
            assert browser.get(path).status_code in (404, 405), path
    assert everything(store) == before


def test_very_large_form_is_refused(browser: TestClient) -> None:
    assert click(browser, "/videos", theme="x" * 200_000).status_code == 403


def test_protective_headers(browser: TestClient) -> None:
    answer = browser.get("/")
    cookie = answer.headers["set-cookie"]
    assert "HttpOnly" in cookie
    assert "SameSite=Strict" in cookie
    assert "frame-ancestors 'self'" in answer.headers["content-security-policy"]
    assert "access-control-allow-origin" not in answer.headers


@pytest.mark.parametrize(
    ("message", "error", "shown"),
    [
        ("Exception in callback _call_connection_lost()", ConnectionResetError(), False),
        ("Exception in callback _call_connection_lost()", ValueError(), True),
        ("Exception in callback something_else()", ConnectionResetError(), True),
        ("A message without an error", None, True),
    ],
)
def test_only_the_harmless_message_is_hidden(message, error, shown):
    details = (type(error), error, None) if error else None
    record = logging.LogRecord("asyncio", logging.ERROR, "", 0, message, (), details)
    assert hide_closed_connections(record) is shown


# --- The folder of the owner ---


def test_the_owner_moves_the_folder(tmp_path, app, browser) -> None:
    home, target = tmp_path, tmp_path.parent / f"{tmp_path.name}-new"
    folders.save(folders.Choice(str(home)))
    page = browser.get("/settings").text
    assert str(home) in page
    assert "Move here" in page
    refused = click(browser, "/settings/folder", folder="Videos")
    assert refused.status_code == 409
    assert 'href="/settings"' in refused.text
    page = click(browser, "/settings/folder", folder=str(target)).text
    assert str(target) in page
    assert "Cancel the move" in page
    assert not target.exists()
    assert "Move here" in click(browser, "/settings/cancel").text


def test_the_folder_window_fills_the_form(browser, monkeypatch) -> None:
    chosen = 'D:\\My "best" & videos'
    monkeypatch.setattr(folders, "choose_in_a_window", lambda _: chosen)
    page = click(browser, "/settings/choose").text
    assert 'value="D:\\My &#34;best&#34; &amp; videos"' in page
    assert folders.read() == folders.Choice()  # nothing is saved before "Move here"


def test_the_demo_moves_nothing(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(folders, "choose_in_a_window", lambda _: pytest.fail("It opened"))
    with TestClient(make_app(tmp_path, demo=True), base_url=SITE) as browser:
        assert "Move here" not in browser.get("/settings").text
        for path in ("choose", "folder", "cancel"):
            answer = click(browser, f"/settings/{path}", folder=str(tmp_path.parent / "x"))
            assert answer.status_code == 409
    assert folders.read() == folders.Choice()


def test_the_page_can_keep_every_opened_line_open() -> None:
    """`refresh.js` knows them by their id. Without one, a line closes by itself after a second."""
    templates = Path(dashboard.__file__).parent / "templates"
    lines = [
        (path.name, tag)
        for path in templates.glob("*.html")
        for tag in re.findall(r"<details\b[^>]*>", path.read_text(encoding="utf-8"))
    ]
    assert lines
    assert [line for line in lines if " id=" not in line[1]] == []
