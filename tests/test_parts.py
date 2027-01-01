"""3D parts of approved videos, for stories of the same country and time. Blender is always fake."""

import json
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from test_rough_scenes import Blender, Builder
from test_storyboard import ADDRESS, CONCEPT, PLAN, click

from shorts_studio import parts, skill_log
from shorts_studio.dashboard.app import create_app
from shorts_studio.database import open_database
from shorts_studio.fakes import fake_modules
from shorts_studio.modules import Modules, Paused, PlanLimit
from shorts_studio.real_steps import real_functions
from shorts_studio.store import Store
from shorts_studio.universe import Universe
from shorts_studio.worker import Worker

LONDON = {"country": "GB", "town": "London", "first_year": 1923, "last_year": 1923}
DESK = {
    "id": "wooden-desk",
    "kind": "thing",
    "what": "An oak desk",
    "only_in_town": False,
    "first_year": 1900,
    "last_year": 1935,
}
TOWER = DESK | {"id": "tower", "kind": "place", "what": "A clock tower", "only_in_town": True}
LABEL = {"town": "", "country": "GB", "first_year": 1900, "last_year": 1935}
NOTICES = (
    "The pictures are computer-generated 3D animation, not real footage."
    ' "Guard" by Some Author (https://example.org/guard), CC BY 4.0, modified'
)
TITLE = {"text": "Bells", "facts": [], "not_a_fact_because": "A name", "warning": ""}
STEPS = ["idea", "shot_list", "storyboard", "preview", "edit", "details", "final_approval"]


class Keeper(Builder):
    """Gives prepared lists of parts, and writes their files unless they are called "lost"."""

    def __init__(self):
        super().__init__()
        self.given: list = []

    def work(self, folder: Path, prompt: str, schema, on_open=None) -> dict:
        if "parts" not in schema["properties"]:
            return super().work(folder, prompt, schema, on_open)
        self.orders.append(prompt)
        assert (folder / "scene.py").read_text(encoding="utf-8") == "finished = 1"
        answer = self.given.pop(0)
        if isinstance(answer, Exception):
            raise answer
        for part in answer:
            if part["id"] != "lost":
                (folder / "parts" / f"{part['id']}.py").write_text("p = 1", encoding="utf-8")
        return {"summary": "Took them out", "parts": answer}


class Stand(Blender):
    def __init__(self):
        super().__init__()
        self.shown: list[tuple[str, str]] = []
        self.broken_parts: set[str] = set()

    def part_command(self, kit: Path, style: str) -> list[str]:
        return ["blender.exe", "--kit", str(kit), "--style", style]

    def show_part(self, part: Path, kind: str, kit: Path, style: str, picture: Path) -> None:
        self.shown.append((part.stem, kind))
        if part.stem in self.broken_parts:
            raise RuntimeError("line 2: NameError")
        picture.write_bytes(b"picture")


class Studio:
    def __init__(self, connection, folder: Path):
        self.store, self.folder = Store(connection), folder
        world = Universe("world", "World", "1.0.0", dict.fromkeys(("motion", "video"), ""), folder)
        world = replace(world, folder=folder / "universes" / "world")
        world.folder.mkdir(parents=True)
        self.parts = world.folder / "parts"
        self.concept = replace(CONCEPT, universe=world)
        self.claude, self.engine = Keeper(), Stand()
        fakes = fake_modules()
        tools = Modules(
            self.claude, fakes.voice, self.engine, fakes.youtube, fakes.pages, fakes.texts
        )
        self.concepts = {CONCEPT.id: self.concept}
        functions = real_functions(self.concepts)
        steps = {name: functions[name] for name in ("storyboard", "final_approval")}
        self.worker = Worker(self.store, steps, tools, folder)
        self.app = create_app(folder / "studio.db", ADDRESS, self.concepts, lambda: True)

    def video(self, until: str = "final_approval", **setting) -> int:
        """A video whose steps before `until` are done."""
        code, finished = self.folder / "code.py", self.folder / "video.mp4"
        code.write_text("finished = 1", encoding="utf-8")
        finished.write_bytes(self.finished)
        details = {"title": "Bells", "description": NOTICES, "texts": [TITLE], "facts": {}}
        details |= {name: {"answer": False, "reason": "R"} for name in ("altered", "for_children")}
        done = {
            "idea": {"ideas": [{"title": "Bells"}]},
            "shot_list": PLAN | {"setting": LONDON | setting},
            "storyboard": {"plan": PLAN},
            "preview": {"scene": {"code": str(code)}},
            "edit": {"video": str(finished)},
            "details": details,
        }
        video = self.store.create_project(CONCEPT.id, "Bells", STEPS)
        for step in STEPS[: STEPS.index(until)]:
            attempt = self.store.start(video, step)
            self.store.finish(attempt, done[step])
            if step in ("idea", "storyboard", "preview"):
                self.store.approve(video, step, attempt, choice=0 if step == "idea" else None)
        return video

    def run(self, *given) -> None:
        self.claude.given = list(given)
        while self.worker.run_next():
            pass

    def kept(self, video: int) -> dict:
        attempt = self.store.attempts(video, "final_approval")[-1]
        assert attempt.output, attempt.error
        assert self.store.step(video, "final_approval").state == "needs_approval"
        return attempt.output["kept"]

    def approve(self, video: int, action: str = "approve", **form):
        attempt = self.store.attempts(video, "final_approval")[-1].id
        with TestClient(self.app, base_url=f"http://{ADDRESS}") as browser:
            page = f"/videos/{video}/final_approval/{action}"
            return click(browser, page, attempt=str(attempt), **form)


@pytest.fixture
def studio(tmp_path: Path, small_video: Path) -> Iterator[Studio]:
    with closing(open_database(tmp_path / "studio.db")) as connection:
        made = Studio(connection, tmp_path)
        made.finished = small_video.read_bytes()
        yield made


# --- Which stories get a part ---


@pytest.mark.parametrize(
    ("label", "setting", "fits"),
    [
        ({}, {}, True),
        ({}, {"town": "Leeds"}, True),
        ({"town": "London"}, {"town": "london"}, True),
        ({"town": "London"}, {"town": "Leeds"}, False),
        ({}, {"country": "IT", "town": "Rome"}, False),
        ({}, {"first_year": 1899}, False),
        ({}, {"last_year": 1936}, False),
        ({"first_year": -60, "last_year": -40}, {"first_year": -44, "last_year": -44}, True),
        ({"country": ""}, {"country": "", "town": ""}, False),
    ],
)
def test_a_part_needs_the_same_place_and_time(label, setting, fits) -> None:
    assert parts.matches(LABEL | label, LONDON | setting) is fits


def test_the_label_is_shown_in_words() -> None:
    assert parts.where_and_when(LONDON) == "London, GB, 1923"
    caesar = {"country": "IT", "town": "", "first_year": -60, "last_year": -40}
    assert parts.where_and_when(caesar) == "IT, 60 BC to 40 BC"


# --- From one video to the next ---


def test_a_part_reaches_only_the_stories_it_belongs_to(studio: Studio) -> None:
    first = studio.video()
    studio.run([DESK, TOWER])
    kept = studio.kept(first)
    assert [part["where"] for part in kept["parts"]] == [
        "GB, 1900 to 1935",
        "London, GB, 1900 to 1935",
    ]
    assert studio.engine.shown == [("wooden-desk", "thing"), ("tower", "place")]
    assert not studio.parts.exists()  # nothing is saved before the owner approves
    page = studio.approve(first).text
    assert "These are saved in the universe" in page
    assert sorted(path.name for path in studio.parts.iterdir()) == ["tower", "wooden-desk"]
    label = json.loads((studio.parts / "tower/part.json").read_text(encoding="utf-8"))
    assert (label["country"], label["town"]) == ("GB", "London")

    for setting, named in (
        ({}, ("wooden-desk", "tower")),
        ({"town": "Leeds"}, ("wooden-desk",)),
        ({"country": "IT", "town": "Rome"}, ()),
        ({"first_year": 1666, "last_year": 1666}, ()),
    ):
        studio.claude.versions = ["roof = 1"]
        studio.video("storyboard", **setting)
        studio.run()
        order = studio.claude.orders[-1]
        for name in ("wooden-desk", "tower"):
            assert (str(studio.parts / name) in order) is (name in named)
        assert ("PARTS OF EARLIER VIDEOS" in order) is bool(named)


def test_a_video_does_not_get_its_own_parts(studio: Studio) -> None:
    video = studio.video()
    studio.run([DESK])
    studio.approve(video)
    assert len(parts.find(studio.concept, LONDON)) == 1
    assert parts.find(studio.concept, LONDON, video) == []


def test_another_look_gets_no_parts(studio: Studio) -> None:
    video = studio.video()
    studio.run([DESK])
    studio.approve(video)
    assert parts.find(replace(studio.concept, style="stylized"), LONDON) == []


def test_a_broken_label_stops_nothing(studio: Studio) -> None:
    for number, text in enumerate(("{", "[]", '{"town": 3}')):
        folder = studio.parts / f"bad-{number}"
        folder.mkdir(parents=True)
        (folder / "part.json").write_text(text, encoding="utf-8")
    assert parts.find(studio.concept, LONDON) == []


def test_an_existing_part_is_never_replaced(studio: Studio) -> None:
    old = studio.parts / "wooden-desk"
    old.mkdir(parents=True)
    (old / "part.py").write_text("old", encoding="utf-8")
    video = studio.video()
    studio.run([DESK], [DESK], [DESK | {"id": "oak-desk"}])
    assert "this id is taken" in studio.claude.orders[1]
    studio.approve(video)
    assert (old / "part.py").read_text(encoding="utf-8") == "old"
    assert (studio.parts / "oak-desk/part.py").is_file()


# --- What Claude gives is checked ---


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"id": "../evil"}, "small letters, digits and dashes"),
        ({"id": "lost"}, "is missing"),
        ({"what": " "}, '"what" is empty'),
        ({"last_year": 1920}, "must include those of the video: London, GB, 1923"),
        ({"first_year": 1000}, "more than 100 years"),
    ],
)
def test_a_wrong_part_goes_back_to_claude(studio: Studio, change, problem) -> None:
    video = studio.video()
    if change.get("id") == "../evil":
        studio.claude.work = lambda folder, prompt, schema, note=None: (
            studio.claude.orders.append(prompt) or {"summary": "", "parts": [DESK | change]}
        )
    studio.run(*[[DESK | change]] * 3)
    assert problem in studio.claude.orders[1]
    assert len(studio.claude.orders) == 3
    kept = studio.kept(video)
    assert kept["parts"] == []
    assert problem in kept["problem"]


def test_a_part_of_a_town_needs_a_town(studio: Studio) -> None:
    video = studio.video(town="")
    studio.run([TOWER], [DESK])
    assert "this video has no town" in studio.claude.orders[1]
    assert [part["id"] for part in studio.kept(video)["parts"]] == ["wooden-desk"]


def test_a_part_that_blender_cannot_build_alone_is_left_out(studio: Studio) -> None:
    studio.engine.broken_parts = {"tower"}
    video = studio.video()
    studio.run(*[[DESK, TOWER]] * 3)
    assert "tower: it does not work alone. line 2: NameError" in studio.claude.orders[1]
    kept = studio.kept(video)
    assert [part["id"] for part in kept["parts"]] == ["wooden-desk"]
    assert "Some 3D parts could not be kept" in studio.approve(video).text


# --- It never stops the video ---


@pytest.mark.parametrize("error", [PlanLimit("Full"), RuntimeError("No answer")])
def test_a_failure_does_not_stop_the_approval(studio: Studio, error) -> None:
    video = studio.video()
    studio.run(error)
    kept = studio.kept(video)
    assert kept["parts"] == []
    assert str(error) in kept["problem"]


def test_an_interruption_starts_again(studio: Studio) -> None:
    video = studio.video()
    studio.run(Paused("The app was closed"), [DESK])
    assert len(studio.kept(video)["parts"]) == 1


def test_claude_is_not_asked_without_a_country_or_a_universe(studio: Studio) -> None:
    nowhere = studio.video(country="", town="")
    studio.run()
    assert studio.kept(nowhere) == {"parts": [], "problem": ""}
    studio.concepts[CONCEPT.id] = replace(CONCEPT, universe=None)
    video = studio.video()
    studio.run()
    assert studio.kept(video) == {"parts": [], "problem": ""}
    assert studio.claude.orders == []


def test_a_new_title_does_not_ask_again(studio: Studio) -> None:
    video = studio.video()
    studio.run([DESK])
    first = studio.kept(video)
    assert studio.approve(video, "refuse", note="A shorter title").status_code == 200
    assert not studio.parts.exists()
    last = studio.store.attempts(video, "details")[-1].output
    studio.store.finish(studio.store.start(video, "details"), last)
    studio.run()
    assert studio.kept(video) == first
    assert len(studio.claude.orders) == 1


def test_an_old_page_saves_nothing(studio: Studio) -> None:
    video = studio.video()
    studio.run([DESK])
    attempt = studio.store.attempts(video, "final_approval")[-1]
    studio.store.reject(video, "final_approval", attempt.id, "No")
    assert studio.approve(video).status_code == 409
    assert not studio.parts.exists()


# --- The page ---


def test_the_owner_sees_the_pictures_before_approving(studio: Studio) -> None:
    video = studio.video()
    studio.run([DESK])
    with TestClient(studio.app, base_url=f"http://{ADDRESS}") as browser:
        page = browser.get(f"/videos/{video}").text
        assert "If you approve, these are saved in the universe" in page
        assert "An oak desk" in page
        place = f"/videos/{video}/final_approval/1/part/wooden-desk"
        assert place in page
        assert browser.get(place).content == b"picture"
        assert browser.get(place.replace("wooden-desk", "other")).status_code == 404
    log = skill_log.read(studio.folder / f"videos/{video}/final_approval/1")
    assert [entry["task"] for entry in log] == ["parts"]
    assert "Kept wooden-desk" in log[0]["delivered"]


def test_lessons_about_the_3d_work_reach_claude(studio: Studio) -> None:
    studio.store.add_lesson(CONCEPT.id, "preview", "Wood is never shiny")
    studio.video()
    studio.run([])
    assert "Wood is never shiny" in studio.claude.orders[0]
