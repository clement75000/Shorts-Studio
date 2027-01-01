"""Simple versions of what the kit does not have, before the storyboard. Blender is always fake."""

from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient
from test_storyboard import (
    ADDRESS,
    CONCEPT,
    DARK,
    FINE,
    PLAN,
    ArtDirector,
    Engine,
    Studio,
    approve,
    lit,
)

from shorts_studio import rough_scenes, skill_log
from shorts_studio.dashboard.app import create_app
from shorts_studio.database import open_database
from shorts_studio.modules import Modules, Paused, PlanLimit
from shorts_studio.preview import make_preview
from shorts_studio.rough_scenes import is_needed
from shorts_studio.worker import Worker


class Builder(ArtDirector):
    """Writes the prepared code, one version per session."""

    def __init__(self):
        super().__init__()
        self.versions: list = ["roof = 1"]
        self.orders: list[str] = []
        self.found: list[str] = []
        self.meanwhile = lambda: None

    def work(self, folder: Path, prompt: str, schema, on_open=None) -> dict:
        self.orders.append(prompt)
        self.found.append((folder / "scene.py").read_text(encoding="utf-8"))
        self.meanwhile()
        version = self.versions.pop(0)
        if isinstance(version, Exception):
            raise version
        (folder / "scene.py").write_text(version, encoding="utf-8")
        return {"summary": "Built a roof"}


class Blender(Engine):
    version, scripts = "5.2", Path("blender")

    def __init__(self):
        super().__init__()
        self.used: list[str] = []

    def frames_folder(self, shot, percent: int) -> Path:
        code = shot.scene.get("code")
        text = Path(code).read_text(encoding="utf-8") if code else ""
        return Path(f"{super().frames_folder(shot, percent)}{len(text)}{text[:4]}")

    def try_command(self, shot, plan: Path) -> list[str]:
        return ["blender.exe", "--plan", str(plan)]

    def check(self, shot, folder: Path) -> None:
        pass

    def stills(self, shot, folder, frames, percent, quick=False) -> list[Path]:
        code = shot.scene["code"]
        text = Path(code).read_text(encoding="utf-8") if code else ""
        if "broken" in text:
            raise RuntimeError("Claude's 3D code, line 3: NameError")
        self.used.append(text)
        return super().stills(shot, folder, frames, percent, quick)


@pytest.fixture
def new(tmp_path: Path):
    with closing(open_database(tmp_path / "studio.db")) as connection:
        studio = Studio(connection, tmp_path)
        studio.claude, studio.engine = Builder(), Blender()
        studio.functions["shot_list"] = studio.note(PLAN)
        tools = vars(studio.worker._modules) | {"claude": studio.claude, "engine": studio.engine}
        studio.worker = Worker(studio.store, studio.functions, Modules(**tools), tmp_path)
        yield studio


def test_the_pictures_show_what_claude_built(new) -> None:
    new.run()
    assert new.engine.used == ["roof = 1"] * 3
    [order] = new.claude.orders
    assert '"sets" says what each place really is' in order
    assert "shot-02 --frames 12" in order
    assert "Never show wounds" in order
    assert CONCEPT.look in order
    board = new.last("storyboard").output
    assert Path(board["scene"]).read_text(encoding="utf-8") == "roof = 1"
    entries = skill_log.read(new.folder / f"videos/{new.video}/storyboard/1")
    assert [entry["task"] for entry in entries] == ["rough", "storyboard_look"]


def test_a_kit_of_its_own_that_has_everything_is_drawn_at_once(new) -> None:
    new.functions["shot_list"] = new.note(PLAN | {"missing": []})
    new.run()
    assert new.claude.orders == []
    assert new.engine.used == [""] * 3
    assert new.last("storyboard").output["scene"] is None


def test_a_neutral_kit_is_never_shown_alone() -> None:
    kit = SimpleNamespace(neutral=True)
    concept = SimpleNamespace(claude_builds=True, kit=kit)
    job = SimpleNamespace(modules=SimpleNamespace(claude=Builder(), engine=Blender()))
    assert is_needed(job, concept, PLAN | {"missing": []})


def test_lessons_reach_the_one_who_builds(new) -> None:
    new.store.add_lesson(CONCEPT.id, "shot_list", "Roofs are wet")
    new.run()
    assert "Roofs are wet" in new.claude.orders[0]


def test_code_that_stops_blender_is_repaired(new) -> None:
    new.claude.versions = ["broken", "roof = 2"]
    new.run()
    assert "line 3: NameError" in new.claude.orders[1]
    assert new.engine.used == ["roof = 2"] * 3


def test_pictures_of_another_story_are_never_shown_instead(new) -> None:
    new.claude.versions = ["broken"] * 3
    new.run()
    failed = new.last("storyboard")
    assert failed.state == "failed"
    assert "line 3: NameError" in failed.error
    assert new.engine.used == []
    new.claude.versions = ["roof = 3"]
    new.store.retry(new.video, "storyboard")
    new.run()
    assert new.claude.found[-1] == "broken"  # it goes on from the saved work
    assert "Repair it" in new.claude.orders[-1]
    assert new.state("storyboard") == "needs_approval"


def test_an_interrupted_session_starts_again(new) -> None:
    new.claude.versions = [Paused("The app was closed"), "roof = 1"]
    new.run()
    assert new.state("storyboard") == "needs_approval"


def test_the_plans_limit_makes_the_step_wait(new) -> None:
    new.claude.versions = [PlanLimit("Full")]
    new.run()
    assert new.state("storyboard") == "waiting"
    assert new.engine.used == []


def test_a_retry_does_not_build_again(new) -> None:
    new.claude.looks = [PlanLimit("Full")]
    new.run()
    assert new.state("storyboard") == "waiting"
    before = len(new.claude.orders)
    new.run()
    assert len(new.claude.orders) == before == 1


def test_the_scenes_follow_a_corrected_plan(new) -> None:
    new.claude.versions = ["roof = 1", "roof = 22"]
    new.claude.looks = [DARK, FINE]
    new.claude.answers = [lit("shot-02", "lamps")]
    new.run()
    assert "The man is lost in the light. Use lamps." in new.claude.orders[1]
    assert new.claude.found[1] == "roof = 1"
    board = new.last("storyboard").output
    assert Path(board["scene"]).read_text(encoding="utf-8") == "roof = 22"


def test_a_failed_correction_keeps_the_pictures_before(new) -> None:
    new.claude.versions = ["roof = 1", RuntimeError("No answer")]
    new.claude.looks = [DARK]
    new.claude.answers = [lit("shot-02", "lamps")]
    new.run()
    board = new.last("storyboard").output
    assert "No answer" in board["problem"]
    assert board["plan"]["shots"][1]["light"] == "daylight"
    assert Path(board["scene"]).read_text(encoding="utf-8") == "roof = 1"


def test_the_page_never_mixes_the_words_and_pictures_of_two_plans(new) -> None:
    app = create_app(new.folder / "studio.db", ADDRESS, {CONCEPT.id: CONCEPT}, lambda: True)
    better = lit("shot-02", "lamps")
    better["shots"][1]["what"] = "The new words."
    pages = []
    stills = new.engine.stills

    def draw(*values, **options):
        pages.append(browser.get(new.page).text)
        return stills(*values, **options)

    new.engine.stills = draw
    new.claude.meanwhile = lambda: pages.append(browser.get(new.page).text)
    new.claude.versions = ["roof = 1", "roof = 22"]
    new.claude.looks = [DARK, FINE]
    new.claude.answers = [better]
    with TestClient(app, base_url=f"http://{ADDRESS}") as browser:
        new.run()
        final = browser.get(new.page).text
    # 1 session, 3 pictures, 1 session, 3 pictures
    assert len(pages) == 8
    assert "The new words." not in pages[4]  # still the pictures of the first plan
    assert "Not drawn yet" not in pages[4]
    assert "The new words." in pages[5]  # none of the first plan's pictures is left
    assert "Not drawn yet" in pages[5]
    assert "The new words." in final
    assert "Claude built simple versions" in final


def test_the_3d_work_goes_on_from_the_approved_pictures(new, monkeypatch) -> None:
    monkeypatch.setattr("shorts_studio.preview.make_video", lambda *_: None)
    monkeypatch.setattr("shorts_studio.preview.over_video", lambda *_: None)
    monkeypatch.setattr("shorts_studio.art_direction.can_look", lambda _: False)
    new.functions["preview"] = lambda job: make_preview(job, CONCEPT)
    new.run()
    approve(new, "storyboard")
    new.claude.versions = ["finished roof"]
    new.run()
    assert new.claude.found[-1] == "roof = 1"
    assert "`rough.py` made the pictures of the storyboard" in new.claude.orders[-1]
    scenes = new.folder / "scenes" / str(new.video)
    assert (scenes / "rough.py").read_text(encoding="utf-8") == "roof = 1"


def test_new_advice_does_not_build_again(new, monkeypatch) -> None:
    new.claude.looks = [PlanLimit("Full")]
    new.run()
    new.store.add_lesson(CONCEPT.id, "shot_list", "Learned during the pause")
    monkeypatch.setattr(rough_scenes, "show_skills", lambda _: ["- a new skill: for dust"])
    new.worker._paused.clear()
    new.run()
    assert new.state("storyboard") == "needs_approval"
    assert len(new.claude.orders) == 1
