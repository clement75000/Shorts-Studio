"""One quick picture per shot, and the owner's changes. Blender is always fake."""

import json
import re
from collections.abc import Iterator
from contextlib import closing
from copy import deepcopy
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from theatre import CONCEPT

from shorts_studio import storyboard
from shorts_studio.dashboard.app import create_app
from shorts_studio.database import open_database
from shorts_studio.fakes import FakeClaude, FakeEngine3D, fake_modules
from shorts_studio.modules import Modules, PlanLimit
from shorts_studio.real_steps import real_functions
from shorts_studio.skills import Skill
from shorts_studio.store import NotAllowed, Store
from shorts_studio.storyboard import ROUNDS
from shorts_studio.video import measure
from shorts_studio.worker import Worker

ADDRESS = "127.0.0.1:8420"
STEPS = ["idea", "script", "voice", "shot_list", "storyboard", "preview"]


def make_shot(number: int, target: str) -> dict:
    cast = [
        {"id": "guard", "spot": "center", "action": "stand", "faces": "camera", "goes_to": ""},
        {"id": "man", "spot": "column", "action": "stand", "faces": "guard", "goes_to": ""},
    ]
    camera = {"framing": "medium", "height": "eye", "move": "still", "target": target}
    text = {"what": f"Shot {number} happens.", "said": "Words.", "why": "It surprises."}
    place = {"place": "room", "light": "daylight", "camera": camera, "cast": cast}
    times = {"line": "line-1", "word": number * 3 - 2}
    times |= {"name": f"shot-{number:02}", "start": number - 1.0, "seconds": 1.0, "frames": 24}
    return times | text | place


PLAN = {
    "seconds": 3.0,
    "frames": 72,
    "cast": [
        {"id": "guard", "model": "guard", "who": "A guard"},
        {"id": "man", "model": "man", "who": "A man"},
    ],
    "shots": [make_shot(1, "guard"), make_shot(2, "man"), make_shot(3, "guard")],
    "missing": ["A cat for shot 2"],
}


WORDS = [{"line": "line-1", "text": "word", "start": i / 3, "end": (i + 1) / 3} for i in range(9)]
BEFORE = {
    "idea": {"ideas": [{"title": "Hall", "end_point": "E"}]},
    "script": {"facts": {}},
    "voice": {"words": WORDS, "seconds": 3.0},
}
FINE = {"notes": []}
DARK = {"notes": [{"shot": 2, "problem": "The man is lost in the light.", "change": "Use lamps."}]}


def lit(name: str, light: str) -> dict:
    """The plan with another light in one shot."""
    plan = deepcopy(PLAN)
    next(shot for shot in plan["shots"] if shot["name"] == name)["light"] = light
    return plan


class ArtDirector(FakeClaude):
    """Looks at pictures. With no prepared look, everything is fine."""

    def __init__(self):
        super().__init__()
        self.looks: list = []
        self.asked: list[str] = []

    def look(self, folder: Path, prompt: str, schema) -> dict:
        self.asked.append(prompt)
        for picture in re.findall(r"shot-\S+\.png", prompt):
            assert (folder / picture).is_file()
        answer = self.looks.pop(0) if self.looks else FINE
        if isinstance(answer, Exception):
            raise answer
        return answer


class Engine(FakeEngine3D):
    def __init__(self):
        super().__init__()
        self.drawn: list[str] = []
        self.broken = self.mistake = ""

    def frames_folder(self, shot, percent: int) -> Path:
        plan = next(x for x in shot.scene["plan"]["shots"] if x["name"] == shot.name)
        seen = json.dumps([plan["light"], plan["camera"], plan["cast"]])
        return Path(re.sub(r"\W", "", seen)[-60:] + plan["light"] + plan["camera"]["framing"])

    def stills(
        self, shot, folder: Path, frames: list[int], percent: int, quick=False
    ) -> list[Path]:
        assert quick and len(frames) == 1
        if shot.name == self.broken:
            raise RuntimeError("Blender stopped")
        self.drawn.append(shot.name)
        made = self.render(shot, folder / self.frames_folder(shot, percent).name, percent)
        if self.mistake:
            text = json.dumps([self.mistake])
            made[0].with_name("mistakes.json").write_text(text, encoding="utf-8")
        return [made[frame - 1] for frame in frames]


class Studio:
    def __init__(self, connection, folder: Path):
        self.store, self.engine, self.folder = Store(connection), Engine(), folder
        fakes = fake_modules()
        self.claude = ArtDirector()
        modules = Modules(
            self.claude, fakes.voice, self.engine, fakes.youtube, fakes.pages, fakes.texts
        )
        self.jobs = []
        self.functions = functions = real_functions({CONCEPT.id: CONCEPT})
        functions |= {"shot_list": self.note(PLAN), "preview": self.note({"video": None})}
        self.worker = Worker(self.store, functions, modules, folder)
        self.video = self.store.create_project(CONCEPT.id, "Hall", STEPS)
        for step, output in BEFORE.items():
            attempt = self.store.start(self.video, step)
            self.store.finish(attempt, output)
            if step != "voice":
                self.store.approve(self.video, step, attempt, choice=0)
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
def new(tmp_path: Path) -> Iterator[Studio]:
    with closing(open_database(tmp_path / "studio.db")) as connection:
        yield Studio(connection, tmp_path)


@pytest.fixture
def studio(new: Studio) -> Studio:
    new.run()
    return new


@pytest.fixture
def browser(new: Studio) -> Iterator[TestClient]:
    app = create_app(new.folder / "studio.db", ADDRESS, {CONCEPT.id: CONCEPT}, lambda: True)
    with TestClient(app, base_url=f"http://{ADDRESS}") as client:
        yield client


def click(browser: TestClient, path: str, **form):
    page = browser.get(path.rsplit("/", 2)[0]).text
    form["form_token"] = re.search(r'name="form_token" value="([^"]+)"', page)[1]
    return browser.post(path, data=form, headers={"Origin": f"http://{ADDRESS}"})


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


# --- Claude finds and corrects the mistakes first ---


def test_claude_corrects_what_the_art_director_finds(new, browser) -> None:
    new.claude.looks = [DARK, FINE]
    new.claude.answers = [lit("shot-02", "lamps")]
    new.run()
    assert new.engine.drawn == ["shot-01", "shot-02", "shot-03", "shot-02"]
    [question] = new.claude.prompts
    assert "Shot 2: The man is lost in the light. Use lamps." in question
    corrected = new.last("shot_list")  # everything after the storyboard uses it
    assert corrected.output["shots"][1]["light"] == "lamps"
    assert corrected.input["corrected_during"] == "storyboard"
    assert new.state("storyboard") == "needs_approval"
    page = browser.get(new.page).text
    assert "Corrected by Claude. Before:" in page
    assert "The man is lost in the light." in page
    old = browser.get(f"{new.page}/storyboard/1/before-0")
    assert old.headers["content-type"] == "image/png"
    approve(new, "storyboard")
    new.run()
    assert new.jobs[-1].results["shot_list"] == corrected.output


def test_what_is_not_solved_is_shown(new, browser) -> None:
    new.claude.looks = [DARK] * 3
    new.claude.answers = [lit("shot-02", "lamps"), lit("shot-02", "golden")]
    new.run()
    assert len(new.claude.asked) == 3  # and then the owner decides
    assert new.last("shot_list").output["shots"][1]["light"] == "golden"
    assert "The art director still sees:" in browser.get(new.page).text


def test_the_best_version_is_used(new) -> None:
    worse = {"notes": DARK["notes"] * 2}
    new.claude.looks = [DARK, worse, worse]
    new.claude.answers = [lit("shot-02", "lamps"), lit("shot-02", "golden")]
    new.run()
    assert len(new.store.attempts(new.video, "shot_list")) == 1
    assert new.last("storyboard").output["changes"] == []


@pytest.mark.parametrize(
    ("looks", "answers"), [([RuntimeError("No")], []), ([{}], []), ([DARK], [])]
)
def test_a_storyboard_that_cannot_be_judged_is_still_shown(new, browser, looks, answers) -> None:
    new.claude.looks, new.claude.answers = looks, answers
    new.run()
    assert new.state("storyboard") == "needs_approval"
    assert "Judge them yourself" in browser.get(new.page).text


def test_the_plans_limit_makes_the_step_wait(new) -> None:
    new.claude.looks = [PlanLimit("Full")]
    new.run()
    assert new.state("storyboard") == "waiting"
    assert len(new.engine.drawn) == 3  # the pictures are kept


def test_the_art_director_gets_what_blender_measured(new) -> None:
    new.engine.mistake = "guard and man are in the same place"
    new.run()
    assert "Measured mistake: guard and man are in the same place" in new.claude.asked[0]


def test_lessons_about_shots_reach_the_art_director(new) -> None:
    new.store.add_lesson(CONCEPT.id, "shot_list", "Never film from behind")
    new.run()
    assert "Never film from behind" in new.claude.asked[0]


def test_a_step_may_only_correct_an_earlier_one_without_approval(new) -> None:
    attempt = new.store.start(new.video, "shot_list")
    for step in ("script", "storyboard"):
        with pytest.raises(NotAllowed):
            new.store.finish(attempt, PLAN, {step: {}})
    assert new.last("shot_list").state == "running"


# --- The owner's notes ---


def ask(studio: Studio, browser, **wishes):
    attempt = studio.last("storyboard").id
    form = {name.replace("shot_", "note.shot-"): text for name, text in wishes.items()}
    return click(browser, f"{studio.page}/storyboard/ask", attempt=attempt, **form)


def refuse(studio: Studio, browser, step: str, note: str, **form):
    attempt = studio.last(step).id
    return click(browser, f"{studio.page}/{step}/refuse", attempt=attempt, note=note, **form)


def approve(studio: Studio, step: str) -> None:
    studio.store.approve(studio.video, step, studio.last(step).id)


def test_the_owner_asks_in_words_and_claude_plans_again(studio, browser) -> None:
    studio.engine.drawn = []
    studio.functions["shot_list"] = studio.note(lit("shot-02", "lamps"))
    ask(studio, browser, shot_02=" Darker,\nplease ", note="Slower")
    wish = "Shot 2: Darker, please\nWhole video: Slower"
    assert studio.state("shot_list") == "waiting"
    studio.run()
    assert studio.jobs[-1].feedback == wish
    assert studio.engine.drawn == ["shot-02"]
    assert wish in studio.claude.asked[-1]  # the art director checks that it was done
    page = browser.get(studio.page).text
    assert "Changed after your note" in page
    assert browser.get(f"{studio.page}/storyboard/2/before-0").status_code == 200
    assert studio.state("storyboard") == "needs_approval"


def test_an_empty_or_old_request_is_refused(studio, browser) -> None:
    assert ask(studio, browser, shot_01=" ").status_code == 409
    path = f"{studio.page}/storyboard/ask"
    assert click(browser, path, attempt="x", note="Darker").status_code == 409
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


@pytest.mark.parametrize("seen", ["storyboard", "preview"])
def test_a_note_on_the_voices_goes_only_to_the_voices(studio, browser, seen) -> None:
    studio.functions["voice"] = studio.note(BEFORE["voice"])
    page = browser.get(studio.page).text
    assert "Ask Claude for other voices" in page
    assert "What should be done again?" not in page  # the other form always plans the shots again
    if seen == "preview":
        approve(studio, "storyboard")
        studio.run()
    studio.jobs.clear()
    assert refuse(studio, browser, seen, "A warmer voice", redo="voice").status_code == 200
    studio.run()
    told = [(job.step, job.feedback) for job in studio.jobs]
    assert told == [("voice", "A warmer voice"), ("shot_list", None)]
    approve(studio, "storyboard")
    studio.run()
    assert (studio.jobs[-1].step, studio.jobs[-1].feedback) == ("preview", None)


def test_a_wrong_choice_is_refused(studio, browser) -> None:
    assert refuse(studio, browser, "storyboard", "x", redo="idea").status_code == 409
    assert studio.state("storyboard") == "needs_approval"


# --- The moving storyboard ---


def with_a_voice(new: Studio, audio: Path) -> None:
    line = {"id": "line-1", "text": "Words", "start": 0.0, "end": 3.0, "speaker": ""}
    script = {"facts": {}, "lines": [{"id": "line-1", "on_screen": ""}], "source_note": ""}
    voice = BEFORE["voice"] | {"audio": str(audio), "lines": [line]}
    for step, output in {"script": script, "voice": voice}.items():
        new.store.retry(new.video, step)
        new.store.finish(new.store.start(new.video, step), output)
        if step == "script":
            approve(new, step)


def test_the_pictures_play_with_the_voice(new, browser, monkeypatch) -> None:
    monkeypatch.setattr(storyboard, "PREVIEW_PERCENT", 50)  # an even size, as real pictures have
    speech = fake_modules().voice.speak("one two three four five", new.folder / "voice.wav")
    with_a_voice(new, speech.audio)
    new.run()
    made = Path(new.last("storyboard").output["video"])
    assert measure(made).seconds == pytest.approx(3, abs=0.1)
    address = f"{new.page}/storyboard/1/video"
    assert f'src="{address}"' in browser.get(new.page).text
    assert browser.get(address).headers["content-type"] == "video/mp4"
    assert "Shot 2, 1.0 s, from 1.0 s" in new.claude.asked[0]


def test_a_storyboard_without_its_video_can_still_be_judged(new, browser) -> None:
    with_a_voice(new, new.folder / "lost.wav")
    new.run()
    assert new.state("storyboard") == "needs_approval"
    assert "could not be played with the voice" in browser.get(new.page).text
    assert browser.get(f"{new.page}/storyboard/1/video").status_code == 404


# --- A pause ---


@pytest.fixture
def advice(new, monkeypatch):
    """Changes everything that can change while a video waits: the skills and the lessons."""

    def change() -> None:
        new.store.add_lesson(CONCEPT.id, "shot_list", "Learned during the pause")
        monkeypatch.setattr(Skill, "pages", lambda *_: "A newer page")

    return change


def test_a_pause_keeps_the_rounds(new, advice) -> None:
    new.claude.looks = [DARK, PlanLimit("Full")]
    new.claude.answers = [lit("shot-02", "lamps")]
    new.run()
    assert new.state("storyboard") == "waiting"
    advice()
    new.worker._paused.clear()
    new.run()
    assert new.state("storyboard") == "needs_approval"
    assert len(new.claude.prompts) == 1  # the plan was not corrected again
    assert len(new.claude.asked) == 3  # only the look that stopped was asked again
    assert "Learned during the pause" in new.claude.asked[2]
    assert new.last("shot_list").output["shots"][1]["light"] == "lamps"
    [change] = new.last("storyboard").output["changes"]
    assert "The man is lost in the light." in change["why"]


def test_a_pause_before_a_correction_keeps_the_look(new) -> None:
    new.claude.looks = [DARK, FINE]
    new.claude.answers = [PlanLimit("Full"), lit("shot-02", "lamps")]
    new.run()
    new.worker._paused.clear()
    new.run()
    assert new.state("storyboard") == "needs_approval"
    assert len(new.claude.asked) == 2


@pytest.mark.parametrize("spoil", ["{", '{"key": 1}', None])
def test_rounds_that_cannot_be_used_start_again(new, spoil) -> None:
    new.claude.looks = [DARK, PlanLimit("Full")]
    new.claude.answers = [lit("shot-02", "lamps")]
    new.run()
    folder = new.folder / "storyboards" / str(new.video)
    if spoil:
        (folder / ROUNDS).write_text(spoil, encoding="utf-8")
    else:
        for picture in (folder / "shot-02").rglob("*.png"):
            picture.unlink()
    new.worker._paused.clear()
    new.run()
    assert new.state("storyboard") == "needs_approval"
    assert new.last("storyboard").output["changes"] == []


def test_running_the_step_again_judges_the_pictures_anew(studio) -> None:
    studio.store.retry(studio.video, "storyboard")
    studio.run()
    assert len(studio.claude.asked) == 2
