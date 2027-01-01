"""The art director looks at the 3D work. Claude and Blender are always pretend ones."""

from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from library import NO_UNIVERSES
from starlette.testclient import TestClient
from test_scene_work import CONCEPT, Artist, Engine, Studio

from shorts_studio import art_direction, scene_work
from shorts_studio.art_direction import (
    LOOKS,
    PASS_MARK,
    SCORES,
    read,
)
from shorts_studio.concepts import Concept, ConceptError, load_concept
from shorts_studio.dashboard.app import create_app
from shorts_studio.database import open_database
from shorts_studio.fakes import _plain_png
from shorts_studio.modules import PlanLimit
from shorts_studio.skills import Skill

LESSON = "Keep a rim of light behind people in dark rooms"


def answer(score: int = 5, *, light: int | None = None, lessons=(), fixes=None, plan=()) -> dict:
    scores = dict.fromkeys(SCORES, score) | ({"light": light} if light else {})
    weak = {
        "shot": "shot-01",
        "criterion": "light",
        "problem": f"The face is black ({light or score}).",
        "fix": "Turn the lamp toward the face.",
    }
    if fixes is None:
        fixes = [] if min(scores.values()) >= PASS_MARK else [weak]
    return {"scores": scores, "fixes": fixes, "for_shot_list": list(plan), "lessons": list(lessons)}


class Team(Artist):
    """An artist and an art director, in separate conversations."""

    def __init__(self, versions, looks):
        super().__init__(*versions)
        self.looks, self.judged, self.seen = list(looks), [], []

    def look(self, folder: Path, prompt: str, schema):
        self.judged.append(prompt)
        self.seen.append(sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*.png")))
        said = self.looks.pop(0)
        if isinstance(said, Exception):
            raise said
        return said


class Camera(Engine):
    def stills(self, shot, folder: Path, frames, percent: int) -> list[Path]:
        folder.mkdir(parents=True, exist_ok=True)
        made = [folder / f"frame_{number:04}.png" for number in frames]
        for picture in made:
            picture.write_bytes(_plain_png(108, 192, b"\x40\x20\x10"))
        return made


@pytest.fixture
def studio(tmp_path: Path):
    with closing(open_database(tmp_path / "studio.db")) as connection:
        yield Studio(connection, tmp_path)


def used(done) -> str:
    return Path(done.output["scene"]["code"]).read_text(encoding="utf-8")


def test_good_pictures_are_approved_at_once(studio: Studio) -> None:
    team = Team(["one"], [answer(4)])
    done = studio.run(team, Camera())
    assert done.error is None
    review = done.output["scene"]["review"]
    assert (review["approved"], review["looks"]) == (True, 1)
    assert len(team.prompts) == 1
    [prompt] = team.judged
    assert "THE STYLE GUIDE" in prompt
    assert "# Scorecard" in prompt
    names = ["frame_0001.png", "frame_0003.png", "frame_0006.png", "strip.png"]
    assert {f"shot-0{n}/{name}" for n in (1, 2) for name in names} <= set(team.seen[0])
    assert f"shot-02, 0.2 s: {', '.join(f'shot-02/{name}' for name in names)}" in prompt
    assert "# Page cinematography" in prompt
    assert "Camera: does not move." in prompt
    assert "Added dust" not in prompt  # it does not know what the artist claims


def test_the_artist_makes_the_fixes(studio: Studio) -> None:
    team = Team(["one", "two"], [answer(light=2), answer()])
    done = studio.run(team, Camera())
    assert "Turn the lamp toward the face." in team.prompts[1]
    assert "Turn the lamp toward the face." in team.judged[1]
    assert team.found[1] == "one"  # it goes on from its own work
    assert used(done) == "two"
    assert studio.engine.used == ["two", "two"]


def test_bad_movement_is_sent_back(studio: Studio) -> None:
    first = answer()
    first["scores"]["motion"] = 2
    fix = {"shot": "shot-02", "criterion": "motion", "problem": "He slides.", "fix": "Plant him."}
    first["fixes"] = [fix]
    team = Team(["one", "two"], [first, answer()])
    assert used(studio.run(team, Camera())) == "two"
    assert "shot-02 (motion): He slides. Do this: Plant him." in team.prompts[1]


def test_corrections_stop_and_the_best_version_is_used(studio: Studio) -> None:
    team = Team(["one", "two", "three"], [answer(light=2), answer(light=3), answer(light=1)])
    done = studio.run(team, Camera())
    assert used(done) == "two"
    review = done.output["scene"]["review"]
    assert (review["approved"], review["looks"], review["scores"]["light"]) == (False, LOOKS, 3)


def test_a_low_score_without_a_fix_does_not_send_the_artist_back(studio: Studio) -> None:
    team = Team(["one"], [answer(light=2, fixes=[], plan=["Start with the feet."])])
    done = studio.run(team, Camera())
    assert len(team.prompts) == 1
    assert done.output["scene"]["review"]["for_shot_list"] == ["Start with the feet."]


@pytest.mark.parametrize("said", [RuntimeError("No answer"), {"scores": {}}, answer(9)])
def test_the_work_is_used_even_if_the_director_cannot_answer(studio: Studio, said) -> None:
    done = studio.run(Team(["one"], [said]), Camera())
    assert done.error is None
    assert used(done) == "one"
    assert done.output["scene"]["review"]["problem"]


def test_a_failed_correction_keeps_the_version_before(studio: Studio) -> None:
    team = Team(["one", "broken", "broken", "broken"], [answer(light=3)])
    done = studio.run(team, Camera())
    assert used(done) == "one"
    assert "NameError" in done.output["scene"]["review"]["problem"]


def test_a_pause_does_not_lose_the_artists_work(studio: Studio) -> None:
    full = PlanLimit("Limit reached")
    studio.run(Team(["one"], [full]), Camera())
    assert studio.store.step(studio.video, "preview").state == "waiting"
    team = Team(["two"], [answer(light=2), answer()])
    done = studio.run(team, Camera())
    assert team.found == ["one"]  # the artist is only asked for the correction
    assert "Turn the lamp" in team.prompts[0]
    assert used(done) == "two"
    assert done.output["scene"]["review"]["looks"] == 2


def test_nothing_is_judged_twice(studio: Studio) -> None:
    studio.run(Team(["one"], [answer()]), Camera())
    studio.store.fail(studio.store.start(studio.video, "preview"), "stopped")
    studio.again()
    team = Team([], [])
    done = studio.run(team, Camera())
    assert team.judged == team.prompts == []
    assert done.output["scene"]["review"]["approved"]


def test_lessons_are_kept_once_the_owner_approves(studio: Studio) -> None:
    team = Team(["one", "two"], [answer(light=2, lessons=[LESSON, "x" * 301]), answer()])
    done = studio.run(team, Camera())
    assert studio.store.lessons() == []
    studio.store.approve(studio.video, "preview", done.id)
    [lesson] = studio.store.lessons(CONCEPT.id, "preview")
    assert (lesson.text, lesson.title, lesson.by_director) == (LESSON, "Hall", True)


def test_a_refused_preview_teaches_only_what_the_owner_says(studio: Studio) -> None:
    done = studio.run(Team(["one"], [answer(lessons=[LESSON])]), Camera())
    studio.store.reject(studio.video, "preview", done.id, "Too dark")
    assert studio.store.lessons() == []


def test_the_artist_and_the_director_get_the_lessons(studio: Studio) -> None:
    studio.store.add_lesson(CONCEPT.id, "preview", LESSON)
    team = Team(["one"], [answer()])
    studio.run(team, Camera())
    assert LESSON in team.prompts[0]
    assert LESSON in team.judged[0]


def test_the_owner_sees_the_scores_and_the_lessons(studio: Studio, tmp_path: Path) -> None:
    looks = [answer(light=3, lessons=[LESSON], plan=["Shot 2 is <long>."])] * LOOKS
    done = studio.run(Team(["one", "two", "three"], looks), Camera())
    address = "127.0.0.1:8420"
    app = create_app(tmp_path / "studio.db", address, {CONCEPT.id: CONCEPT}, lambda: True)
    with TestClient(app, base_url=f"http://{address}") as browser:
        page = browser.get(f"/videos/{studio.video}").text
        assert "still sees weak points after 3 looks" in page
        assert "light 3" in page
        assert "The face is black (3)." in page
        assert "Shot 2 is &lt;long&gt;." in page
        studio.store.approve(studio.video, "preview", done.id)
        page = browser.get("/lessons").text
        assert LESSON in page
        assert "From the art director, on “Hall”" in page


def test_an_answer_about_an_unknown_shot_is_refused() -> None:
    said = answer(light=2)
    with pytest.raises(ValueError, match="does not exist"):
        read(said, ["shot-02"])


def test_a_concept_without_a_style_guide_still_works(studio: Studio) -> None:
    plain = replace(CONCEPT, art_direction="")
    assert "THE STYLE GUIDE" not in plain.style_guide
    assert plain.look in plain.style_guide


def test_an_empty_style_guide_is_a_mistake(tmp_path: Path) -> None:
    folder = CONCEPT.folder.copy(tmp_path / CONCEPT.id)
    (folder / "art_direction" / "stylized.md").write_text(" ", encoding="utf-8")
    with pytest.raises(ConceptError, match="stylized.md: this file is empty"):
        load_concept(folder, NO_UNIVERSES)


def test_the_universe_reaches_the_artist_and_the_director(studio: Studio, monkeypatch) -> None:
    monkeypatch.setattr(Concept, "world", lambda self, work: f"WORLD {work}")
    team = Team(["one"], [answer()])
    studio.run(team, Camera())
    assert "WORLD video" in team.prompts[0]
    assert "WORLD video" in team.judged[0]


def test_new_advice_during_a_pause_keeps_the_rounds(studio: Studio, monkeypatch) -> None:
    team = Team(["one", PlanLimit("Limit reached")], [answer(light=2)])
    studio.run(team, Camera())
    studio.store.add_lesson(CONCEPT.id, "preview", "Learned during the pause")
    monkeypatch.setattr(Skill, "pages", lambda *_: "A newer page")
    monkeypatch.setattr(scene_work, "show_skills", lambda _: ["- a new skill: for dust"])
    team = Team(["two"], [answer()])
    done = studio.run(team, Camera())
    assert done.output["scene"]["review"]["looks"] == 2  # the first look still counts
    assert "Turn the lamp" in team.prompts[0]
    for new in ("Learned during the pause", "A newer page", "a new skill"):
        assert new in team.prompts[0]  # the work that is left gets the new advice


def test_a_new_order_of_the_app_is_judged_again(studio: Studio, monkeypatch) -> None:
    studio.run(Team(["one", PlanLimit("Limit reached")], [answer(light=2)]), Camera())
    monkeypatch.setattr(art_direction, "PROMPT", f"{art_direction.PROMPT}- Judge the sky too.")
    team = Team(["two"], [answer()])
    done = studio.run(team, Camera())
    assert done.output["scene"]["review"]["looks"] == 1
