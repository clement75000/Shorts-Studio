"""One quick picture per shot, and the owner's changes. Blender is always fake."""

import json
import re
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from shorts_studio.concepts import load_concept
from shorts_studio.dashboard.app import create_app
from shorts_studio.database import open_database
from shorts_studio.fakes import FakeEngine3D, fake_modules
from shorts_studio.modules import Modules
from shorts_studio.paths import CONCEPTS
from shorts_studio.real_steps import real_functions
from shorts_studio.shots import change_by_hand
from shorts_studio.store import NotAllowed, Store
from shorts_studio.worker import Worker

CONCEPT = load_concept(CONCEPTS / "last_60_seconds")
ADDRESS = "127.0.0.1:8420"
STEPS = ["shot_list", "storyboard", "preview"]


def make_shot(number: int, target: str) -> dict:
    cast = [
        {"id": "guard", "spot": "center", "action": "stand", "faces": "camera", "goes_to": ""},
        {"id": "man", "spot": "column", "action": "stand", "faces": "guard", "goes_to": ""},
    ]
    camera = {"framing": "medium", "height": "eye", "move": "still", "target": target}
    text = {"what": f"Shot {number} happens.", "said": "Words.", "why": "It surprises."}
    place = {"place": "palace_hall", "light": "daylight", "camera": camera, "cast": cast}
    times = {"name": f"shot-{number:02}", "start": number - 1.0, "seconds": 1.0, "frames": 24}
    return times | text | place


PLAN = {
    "seconds": 3.0,
    "frames": 72,
    "cast": [
        {"id": "guard", "model": "roman_soldier", "who": "A guard"},
        {"id": "man", "model": "roman_man", "who": "A man"},
    ],
    "shots": [make_shot(1, "guard"), make_shot(2, "man"), make_shot(3, "guard")],
    "missing": ["A cat for shot 2"],
}


class Engine(FakeEngine3D):
    def __init__(self):
        super().__init__()
        self.drawn: list[str] = []
        self.broken = ""

    def frames_folder(self, shot, percent: int) -> Path:
        plan = next(x for x in shot.scene["plan"]["shots"] if x["name"] == shot.name)
        seen = json.dumps([plan["light"], plan["camera"], plan["cast"]])
        return Path(re.sub(r"\W", "", seen)[-60:] + plan["light"] + plan["camera"]["framing"])

    def stills(self, shot, folder: Path, frames: list[int], percent: int) -> list[Path]:
        if shot.name == self.broken:
            raise RuntimeError("Blender stopped")
        self.drawn.append(shot.name)
        made = self.render(shot, folder / self.frames_folder(shot, percent).name, percent)
        return [made[frame - 1] for frame in frames]


class Studio:
    def __init__(self, connection, folder: Path):
        self.store, self.engine, self.folder = Store(connection), Engine(), folder
        fakes = fake_modules()
        modules = Modules(fakes.claude, fakes.voice, self.engine, fakes.youtube, fakes.pages)
        self.jobs = []
        functions = real_functions({CONCEPT.id: CONCEPT})
        functions |= {"shot_list": self.note(PLAN), "preview": self.note({"video": None})}
        self.worker = Worker(self.store, functions, modules, folder)
        self.video = self.store.create_project(CONCEPT.id, "Hall", STEPS)
        self.page = f"/videos/{self.video}"

    def note(self, output):
        def work(job):
            self.jobs.append(job)
            return output

        return work

    def run(self) -> None:
        while self.worker.run_next():
            pass

    def last(self, step: str):
        return self.store.attempts(self.video, step)[-1]

    def state(self, step: str) -> str:
        return self.store.step(self.video, step).state


@pytest.fixture
def studio(tmp_path: Path) -> Iterator[Studio]:
    with closing(open_database(tmp_path / "studio.db")) as connection:
        made = Studio(connection, tmp_path)
        made.run()
        yield made


@pytest.fixture
def browser(studio: Studio) -> Iterator[TestClient]:
    app = create_app(studio.folder / "studio.db", ADDRESS, {CONCEPT.id: CONCEPT}, lambda: True)
    with TestClient(app, base_url=f"http://{ADDRESS}") as client:
        yield client


def click(browser: TestClient, path: str, **form):
    page = browser.get(path.rsplit("/", 2)[0]).text
    form["form_token"] = re.search(r'name="form_token" value="([^"]+)"', page)[1]
    return browser.post(path, data=form, headers={"Origin": f"http://{ADDRESS}"})


def fields_of(page: str) -> dict[str, str]:
    """What the browser sends when the owner saves the storyboard's form."""
    form = page.split("/storyboard/change")[1].split("</form>")[0]
    assert 'class="shots"' in form  # refresh.js warns before unsaved changes are lost
    fields = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', form))
    fields |= dict(re.findall(r'<textarea name="([^"]+)"[^>]*>([^<]*)<', form))
    for name, options in re.findall(r'<select name="([^"]+)">(.*?)</select>', form, re.DOTALL):
        fields[name] = re.search(r'value="([^"]*)" selected', options)[1]
    return fields


# --- The pictures ---


def test_every_shot_gets_a_picture_and_waits_for_the_owner(studio, browser) -> None:
    assert studio.engine.drawn == ["shot-01", "shot-02", "shot-03"]
    assert studio.state("storyboard") == "needs_approval"
    assert studio.state("preview") == "waiting"  # the long work has not started
    page = browser.get(studio.page).text
    assert "A cat for shot 2" in page
    assert "Why: It surprises." in page
    picture = browser.get(f"{studio.page}/storyboard/1/shot-02")
    assert picture.headers["content-type"] == "image/png"


@pytest.mark.parametrize("address", ["1/shot-09", "2/shot-01", "1/..%5Cstudio.db", "x/shot-01"])
def test_only_the_storyboards_pictures_are_shown(studio, browser, address) -> None:
    assert browser.get(f"{studio.page}/storyboard/{address}").status_code in (404, 422)


def test_pictures_are_kept_after_a_failure(studio, browser) -> None:
    for folder in (studio.folder / "storyboards").glob("*/shot-0[23]"):
        for picture in folder.rglob("*.png"):
            picture.unlink()
    studio.engine.drawn, studio.engine.broken = [], "shot-03"
    studio.store.retry(studio.video, "storyboard")
    studio.run()
    assert studio.state("storyboard") == "failed"
    assert studio.engine.drawn == ["shot-02"]
    assert "Not drawn yet" in browser.get(studio.page).text
    studio.engine.broken = ""
    studio.store.retry(studio.video, "storyboard")
    studio.run()
    assert studio.engine.drawn == ["shot-02", "shot-03"]


# --- The owner's changes ---


def test_only_the_changed_shot_is_drawn_again(studio, browser) -> None:
    studio.engine.drawn = []
    fields = fields_of(browser.get(studio.page).text)
    fields |= {"shot-02.light": "lamps", "shot-03.what": "He  looks\nup."}
    assert click(browser, f"{studio.page}/storyboard/change", **fields).status_code == 200
    plan = studio.last("shot_list")
    assert plan.input["changed_by_owner"] == ["shot-02, light", "shot-03, what happens"]
    assert plan.output["shots"][1]["light"] == "lamps"
    assert plan.output["shots"][2]["what"] == "He looks up."
    assert plan.output["shots"][0] == PLAN["shots"][0]
    studio.run()
    assert studio.engine.drawn == ["shot-02"]
    assert len(studio.jobs) == 1  # Claude did not plan again
    assert studio.state("storyboard") == "needs_approval"
    assert "Changed by you: light." in browser.get(studio.page).text


def test_a_save_without_a_change_is_refused(studio, browser) -> None:
    fields = fields_of(browser.get(studio.page).text)
    answer = click(browser, f"{studio.page}/storyboard/change", **fields)
    assert answer.status_code == 409
    assert "Nothing was changed" in answer.text


@pytest.mark.parametrize(
    ("form", "problem"),
    [
        ({"shot-01.light": "laser"}, "laser"),
        ({"shot-01.what": " "}, "does not say what"),
        ({"shot-01.what": "x" * 501}, "at most 500"),
        ({"shot-01.cast.0.spot": "column"}, "at the same spot"),
        ({"shot-01.cast.1.action": "kneel"}, "cannot do"),
        ({"shot-02.target": "guard"}, "same view"),
        ({"shot-01.place": "moon"}, "Nothing was changed"),
    ],
)
def test_wrong_changes_are_explained(form, problem) -> None:
    with pytest.raises(NotAllowed, match=problem):
        change_by_hand(PLAN, CONCEPT.kit, form)


def test_an_old_page_cannot_change_newer_shots(studio, browser) -> None:
    fields = fields_of(browser.get(studio.page).text) | {"shot-01.light": "lamps"}
    path = f"{studio.page}/storyboard/change"
    assert click(browser, path, **fields).status_code == 200
    assert click(browser, path, **fields).status_code == 409
    assert click(browser, path, **(fields | {"attempt": "x"})).status_code == 409
    assert len(studio.store.attempts(studio.video, "shot_list")) == 2


# --- The owner's notes ---


def refuse(studio: Studio, browser, step: str, note: str, **form):
    attempt = studio.last(step).id
    return click(browser, f"{studio.page}/{step}/refuse", attempt=attempt, note=note, **form)


def approve(studio: Studio, step: str) -> None:
    studio.store.approve(studio.video, step, studio.last(step).id)


def test_a_refused_storyboard_plans_the_shots_again(studio, browser) -> None:
    refuse(studio, browser, "storyboard", "Start outside")
    studio.run()
    assert [job.feedback for job in studio.jobs] == [None, "Start outside"]
    assert studio.state("storyboard") == "needs_approval"


def test_a_note_on_the_preview_goes_where_the_owner_says(studio, browser) -> None:
    approve(studio, "storyboard")
    studio.run()
    assert "What should be done again?" in browser.get(studio.page).text
    refuse(studio, browser, "preview", "Move the arms", redo="preview")
    studio.run()
    assert [(job.step, job.feedback) for job in studio.jobs[1:]] == [
        ("preview", None),
        ("preview", "Move the arms"),
    ]
    refuse(studio, browser, "preview", "Another room")  # the plan is the usual choice
    studio.run()
    assert (studio.jobs[-1].step, studio.jobs[-1].feedback) == ("shot_list", "Another room")


def test_a_note_for_the_3d_work_does_not_change_the_plan(studio, browser) -> None:
    approve(studio, "storyboard")
    studio.run()
    refuse(studio, browser, "preview", "Move the arms", redo="preview")
    studio.store.retry(studio.video, "shot_list")
    studio.run()
    assert (studio.jobs[-1].step, studio.jobs[-1].feedback) == ("shot_list", None)


def test_a_wrong_choice_is_refused(studio, browser) -> None:
    assert refuse(studio, browser, "storyboard", "x", redo="idea").status_code == 409
    assert studio.state("storyboard") == "needs_approval"
