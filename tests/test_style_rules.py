"""The visual rules of a universe follow its saved style, and a video can take that style."""

import json
from contextlib import closing
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from test_dashboard import ADDRESS, SITE, click
from test_styles import CODE, FELT, REAL
from test_universe import ROME, make_concept, write_universe
from test_universe_step import script, universe  # noqa: F401 - a fixture

from shorts_studio import real_steps, skill_log, style_rules, styles
from shorts_studio.concepts import load_concept
from shorts_studio.dashboard.app import create_app
from shorts_studio.database import open_database
from shorts_studio.fakes import fake_modules
from shorts_studio.store import NotAllowed, Store
from shorts_studio.universe import PACKAGES, load_universe
from shorts_studio.worker import Worker

STYLE = "visual.style"
FIX = {"path": STYLE, "value": "Soft felt", "why": "It said warm and dark."}


@pytest.fixture
def harbor(tmp_path: Path) -> Path:
    folder = write_universe(tmp_path / "universes" / "harbor")
    canon = universe("Harbor") | {"id": "harbor", "version": "0.9.0"}
    (folder / "universe.json").write_text(json.dumps(canon), encoding="utf-8")
    for work in PACKAGES:
        path = folder / "contexts" / f"series-{work}.json"
        path.write_text(path.read_text(encoding="utf-8").replace("1.0.0", "0.9.0"), "utf-8")
    (folder / "parts").mkdir()
    styles.save(folder, FELT, CODE)
    return folder


class Studio:
    """The real way to a step, with a pretend shot list and storyboard."""

    def __init__(self, connection, folder: Path, monkeypatch):
        self.source, self.universes = make_concept(folder, ROME), folder / "universes"
        self.concepts = {}
        self.load()
        self.seen = []
        monkeypatch.setattr(real_steps, "plan_shots", self._step("shot_list"))
        monkeypatch.setattr(real_steps, "draw_storyboard", self._step("storyboard"))
        self.modules, self.store = fake_modules(), Store(connection)
        functions = real_steps.real_functions(self.concepts)
        self.worker = Worker(self.store, functions, self.modules, folder)
        app = create_app(folder / "studio.db", ADDRESS, self.concepts, lambda: True)
        self.browser = TestClient(app, base_url=SITE)
        self.video = self.store.create_project(
            next(iter(self.concepts)), "Rome", ["shot_list", "storyboard"]
        )

    def _step(self, name: str):
        def run(job, concept):
            self.seen.append((name, concept))
            return {"shots": [], "seconds": 1, "frames": 24, **concept.style_mark}

        return run

    def load(self) -> None:
        concept = load_concept(self.source, self.universes)
        self.concepts[concept.id] = concept

    def run(self, *answers) -> None:
        self.modules.claude.answers.extend({"changes": answer} for answer in answers)
        while self.worker.run_next():
            pass


@pytest.fixture
def studio(tmp_path: Path, harbor: Path, monkeypatch):
    with closing(open_database(tmp_path / "studio.db")) as connection:
        yield Studio(connection, tmp_path, monkeypatch)


def canon(folder: Path) -> dict:
    return json.loads((folder / "universe.json").read_text(encoding="utf-8"))


# --- The rules of the universe ---


def test_the_rules_follow_a_new_style_once(studio: Studio, harbor: Path, tmp_path: Path) -> None:
    before = canon(harbor)
    studio.run([FIX])
    after = canon(harbor)
    assert after["visual"].pop("style") == "Soft felt"
    assert before["visual"].pop("style") == "Warm and dark"
    assert after | {"version": ""} == before | {"version": ""}  # nothing else changed
    [prompt] = studio.modules.claude.prompts  # the storyboard did not ask again
    assert "All is felt." in prompt
    assert 'visual.color.palette.ember.role: "accent"' in prompt
    assert "anchors.light" not in prompt
    # The step already works with the new version.
    assert [concept.universe.version for _, concept in studio.seen] == ["1.0.0", "1.0.0"]
    assert load_universe(harbor).rules_for == 1
    assert styles.load(harbor) == studio.seen[0][1].saved_style
    [change] = styles.rules_note(harbor)["changes"]
    assert (change["before"], change["why"]) == ("Warm and dark", FIX["why"])
    old = tmp_path / "backups" / "universes" / "harbor-0.9.0"
    assert canon(old)["visual"]["style"] == "Warm and dark"
    assert load_universe(old.rename(old.with_name("harbor"))).version == "0.9.0"
    page = studio.browser.get("/universes").text
    assert "Soft felt" in page and "Before: Warm and dark" in page


def test_rules_that_fit_stay_as_they_are(studio: Studio, harbor: Path) -> None:
    before = canon(harbor)
    studio.run([{**FIX, "value": "Warm and dark"}])
    assert canon(harbor) == before
    assert styles.rules_note(harbor) == {"style": 1, "changes": []}


@pytest.mark.parametrize("path", ["anchors.light.rule", "forbidden.neon.rule", "visual.new", "id"])
def test_only_visual_rules_can_change(studio: Studio, harbor: Path, path: str) -> None:
    before = canon(harbor)
    studio.run(*[[FIX, {**FIX, "path": path}]] * style_rules.DRAFTS)
    assert f"{path} is not one of the paths" in studio.modules.claude.prompts[-1]
    assert (
        f"{path} is not one of the paths"
        in studio.store.attempts(studio.video, "shot_list")[-1].error
    )
    assert canon(harbor) == before
    assert not styles.rules_note(harbor)


def test_what_the_skill_refuses_goes_back_to_claude(studio, harbor, monkeypatch) -> None:
    said = [(["visual.style: too vague"], []), ([], [])]
    monkeypatch.setattr(style_rules.universe_tool, "check", lambda folder: said.pop(0))
    studio.run([{**FIX, "value": "Nice"}], [FIX])
    assert "visual.style: too vague" in studio.modules.claude.prompts[1]
    assert canon(harbor)["visual"]["style"] == "Soft felt"


def test_a_failed_copy_puts_the_old_version_back(studio, harbor, monkeypatch) -> None:
    copy, before = style_rules._copy_over, canon(harbor)

    def fail_once(source, target):
        copy(source, target)
        monkeypatch.setattr(style_rules, "_copy_over", copy)
        raise OSError("The disk is full")

    monkeypatch.setattr(style_rules, "_copy_over", fail_once)
    studio.run([FIX])
    assert canon(harbor) == before
    assert load_universe(harbor).version == "0.9.0"
    assert not styles.rules_note(harbor)


def test_a_video_in_an_older_style_changes_no_rule(studio: Studio, harbor: Path) -> None:
    studio.run([FIX])
    styles.save(harbor, REAL)
    studio.load()
    studio.store.retry(studio.video, "storyboard")
    studio.run()
    assert studio.seen[-1][1].style_id == "felt"
    assert len(studio.modules.claude.prompts) == 1
    assert "win over those rules" in next(iter(studio.concepts.values())).world("video")
    assert "win over those rules" not in studio.seen[-1][1].world("video")


def test_the_task_is_listed_only_when_it_is_needed(studio: Studio) -> None:
    def names() -> list[str]:
        concept = next(iter(studio.concepts.values()))
        return [name for name, _ in skill_log.planned(["shot_list"], concept)]

    assert skill_log.RULES in names()
    studio.run([FIX])
    assert skill_log.RULES not in names()


# --- Another style for a video in progress ---


def test_a_video_takes_the_new_style(studio: Studio, harbor: Path) -> None:
    studio.run([FIX])
    page = f"/videos/{studio.video}"
    assert "Use the new style" not in studio.browser.get(page).text
    styles.save(harbor, REAL)
    studio.load()
    assert "Use the new style" in studio.browser.get(page).text
    assert click(studio.browser, f"{page}/style", version="2").status_code < 400
    shots = studio.store.attempts(studio.video, "shot_list")
    assert [shot.output["style_version"] for shot in shots] == [1, 2]
    assert studio.store.step(studio.video, "shot_list").finished
    assert studio.store.step(studio.video, "storyboard").out_of_date
    assert "Use the new style" not in studio.browser.get(page).text
    studio.run([])
    assert [name for name, _ in studio.seen] == ["shot_list", "storyboard", "storyboard"]
    assert studio.seen[-1][1].style_id == "film"
    assert styles.rules_note(harbor)["style"] == 2


def test_an_old_page_cannot_choose_a_style(studio: Studio, harbor: Path) -> None:
    studio.run([FIX])
    styles.save(harbor, REAL)
    studio.load()
    click(studio.browser, f"/videos/{studio.video}/style", version="7")
    assert len(studio.store.attempts(studio.video, "shot_list")) == 1


def test_shots_of_an_old_script_cannot_take_a_style(studio: Studio) -> None:
    studio.run([FIX])
    studio.store.retry(studio.video, "shot_list")
    with pytest.raises(NotAllowed, match="Wait until the shots"):
        studio.store.restyle(studio.video, {"style_version": 2})
