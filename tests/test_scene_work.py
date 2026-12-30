"""Claude's 3D work. Claude and Blender are always pretend ones."""

import ast
import json
import subprocess
import sys
from contextlib import closing, contextmanager
from pathlib import Path

import pytest

from shorts_studio import scene_work, skill_log
from shorts_studio.blender_engine import EngineError
from shorts_studio.concepts import load_concept
from shorts_studio.database import open_database
from shorts_studio.fakes import FakeClaude, FakeEngine3D, fake_modules
from shorts_studio.modules import Modules, Paused, PlanLimit
from shorts_studio.paths import CONCEPTS
from shorts_studio.real_steps import real_functions
from shorts_studio.render import describe_progress
from shorts_studio.scene_work import HELPER
from shorts_studio.skills import SkillError
from shorts_studio.store import Store
from shorts_studio.worker import Worker

CONCEPT = load_concept(CONCEPTS / "last_60_seconds")
CAMERA = {"framing": "wide", "height": "eye", "move": "still", "target": "center"}
SHOT = {"start": 0, "seconds": 0.25, "frames": 6, "what": "A hall", "said": "", "cast": []}
SHOT |= {"place": "palace_hall", "light": "daylight", "camera": CAMERA}
SHOTS = [SHOT | {"name": f"shot-{n:02}"} for n in (1, 2)]
PLAN = {"seconds": 0.5, "frames": 12, "cast": [], "missing": [], "shots": SHOTS}


class Artist(FakeClaude):
    """Writes the prepared code, one version per session."""

    def __init__(self, *versions):
        super().__init__()
        self.versions, self.found = list(versions), []

    def work(self, folder: Path, prompt: str, schema, on_open=None):
        self.prompts.append(prompt)
        on_open(r"F:\\app\.claude\skills\blender-animation\SKILL.md")
        self.found.append((folder / "scene.py").read_text(encoding="utf-8"))
        version = self.versions.pop(0)
        if isinstance(version, Exception):
            raise version
        (folder / "scene.py").write_text(version, encoding="utf-8")
        return {"summary": "Added dust\nand warm light"}


class Engine(FakeEngine3D):
    """Refuses code that says "broken", as Blender would."""

    version, scripts = "5.2", Path("blender")

    def __init__(self, own_scenes_work: bool = True):
        super().__init__()
        self.used, self.own_scenes_work = [], own_scenes_work
        self.said, self.attempt = [], Path()

    def frames_folder(self, shot, percent: int) -> Path:
        return Path(shot.name)

    def try_command(self, shot, plan: Path) -> list[str]:
        return ["blender.exe", "--plan", str(plan), "--code", shot.scene["code"]]

    def check(self, shot, folder: Path) -> None:
        self.said.append(describe_progress(self.attempt))
        code = shot.scene["code"]
        if not code and not self.own_scenes_work:
            raise EngineError("soldier.zip is not in the assets folder")
        text = Path(code).read_text(encoding="utf-8") if code else ""
        if "broken" in text:
            raise EngineError("Claude's 3D code, line 3: NameError")
        if "crowded" in text:
            folder.mkdir(parents=True, exist_ok=True)
            said = json.dumps(["antony and trebonius stand in the same place"])
            (folder / "mistakes.json").write_text(said, encoding="utf-8")

    def render(self, shot, folder: Path, percent: int = 100) -> list[Path]:
        code = shot.scene["code"]
        text = Path(code).read_text(encoding="utf-8") if code else ""
        if "stops later" in text:
            raise EngineError("shot-01: the graphics card has no memory left")
        self.used.append(text)
        return super().render(shot, folder)  # FFmpeg needs even sizes


class Studio:
    def __init__(self, connection, folder: Path):
        self.folder, self.store = folder, Store(connection)
        self.video = self.store.create_project(CONCEPT.id, "Hall", ["shot_list", "preview"])
        self.store.finish(self.store.start(self.video, "shot_list"), PLAN)

    def run(self, claude, engine=None):
        self.engine = engine or Engine()
        number = len(self.store.attempts(self.video, "preview")) + 1
        self.engine.attempt = self.folder / f"videos/{self.video}/preview/{number}"
        modules = vars(fake_modules()) | {"claude": claude, "engine": self.engine}
        steps = {"preview": real_functions({CONCEPT.id: CONCEPT})["preview"]}
        Worker(self.store, steps, Modules(**modules), self.folder).run_next()
        return self.store.attempts(self.video, "preview")[-1]

    def again(self) -> None:
        self.store.retry(self.video, "preview")


@pytest.fixture
def studio(tmp_path: Path):
    with closing(open_database(tmp_path / "studio.db")) as connection:
        yield Studio(connection, tmp_path)


def test_the_computer_stays_awake_while_claude_works(studio: Studio, monkeypatch) -> None:
    moments = []

    @contextmanager
    def awake():
        moments.append("awake")
        yield
        moments.append("may sleep")

    class Slow(Artist):
        def work(self, *order):
            moments.append("works")
            return super().work(*order)

    monkeypatch.setattr(scene_work, "awake", awake)
    studio.run(Slow("good = 1"))
    assert moments == ["awake", "works", "may sleep"]


def test_claude_improves_every_shot(studio: Studio) -> None:
    claude = Artist("good = 1")
    done = studio.run(claude)
    assert done.error is None
    assert done.output["scene"]["summary"] == "Added dust and warm light"
    assert Path(done.output["scene"]["code"]).read_text() == "good = 1"
    assert studio.engine.used == ["good = 1", "good = 1"]
    work = studio.folder / "scenes" / str(studio.video)
    assert json.loads((work / "plan.json").read_text())["shots"] == PLAN["shots"]
    compile((work / "try_shot.py").read_text(encoding="utf-8"), "try_shot.py", "exec")


@pytest.mark.parametrize(
    ("asked", "used"),
    [
        (["--out", "tries/a"], "tries/a"),
        (["--out=tries/a"], "tries/a"),
        (["--out", "/tries/a"], "tries/a"),  # as when Claude left files in C:\\tries
        (["--out", "../elsewhere"], "tries/elsewhere"),
    ],
)
def test_claudes_tries_stay_in_its_folder(tmp_path: Path, asked, used) -> None:
    show = [sys.executable, "-c", "import sys; print(sys.argv[1:])"]
    helper = tmp_path / "work" / "try_shot.py"
    helper.parent.mkdir()
    helper.write_text(HELPER.format(command=show), encoding="utf-8")
    command = [sys.executable, str(helper), "shot-01", "--frames", "1", *asked]
    said = subprocess.run(command, capture_output=True, text=True, check=True, cwd=tmp_path)  # noqa: S603
    given = ast.literal_eval(said.stdout.splitlines()[-1])
    wanted = str((helper.parent / used).resolve())
    assert given == ["--shot", "shot-01", "--frames", "1", "--out", wanted]


def test_claude_knows_the_skills_and_the_rules(studio: Studio) -> None:
    claude = Artist("good = 1")
    studio.run(claude)
    [prompt] = claude.prompts
    assert "blender-camera-framing" in prompt
    assert "motion-video-design" in prompt
    assert "Never show wounds" in prompt
    assert "Nobody is a statue" in prompt
    assert "# Page animation-principles" in prompt  # it cannot be skipped
    assert CONCEPT.look in prompt


def test_code_that_does_not_run_is_repaired(studio: Studio) -> None:
    claude = Artist("broken", "good = 2")
    done = studio.run(claude)
    assert "line 3: NameError" in claude.prompts[1]
    assert Path(done.output["scene"]["code"]).read_text() == "good = 2"


@pytest.mark.parametrize("versions", [["broken"] * 3, [RuntimeError("No answer")]])
def test_plain_scenes_are_never_made_instead(studio: Studio, versions) -> None:
    failed = studio.run(Artist(*versions))
    assert failed.state == "failed"
    assert "no preview was made" in failed.error
    assert studio.engine.used == []
    [*_, last] = skill_log.read(studio.engine.attempt)
    assert (last["task"], last["state"]) == ("build", "stopped")


def test_the_next_try_goes_on_from_the_saved_work(studio: Studio) -> None:
    studio.run(Artist("broken", "broken", "broken"))
    studio.again()
    claude = Artist("good = 1")
    assert studio.run(claude).error is None
    assert claude.found == ["broken"]
    assert "Read it first and go on from it" in claude.prompts[0]


def test_measured_mistakes_are_corrected_before_the_preview(studio: Studio) -> None:
    claude = Artist("crowded", "good = 1")
    done = studio.run(claude)
    assert "shot-01: antony and trebonius stand in the same place" in claude.prompts[1]
    assert Path(done.output["scene"]["code"]).read_text() == "good = 1"


@pytest.mark.parametrize("second", ["broken", RuntimeError("No answer"), "crowded again"])
def test_a_failed_correction_of_a_mistake_keeps_work_that_runs(studio: Studio, second) -> None:
    versions = [second, "broken"] if second == "broken" else [second]
    done = studio.run(Artist("crowded", *versions))
    assert done.error is None
    assert "crowded" in Path(done.output["scene"]["code"]).read_text()


def test_work_that_stops_during_the_render_is_repaired_at_once(studio: Studio) -> None:
    claude = Artist("stops later", "good = 3")
    done = studio.run(claude)
    assert done.error is None
    assert "no memory left" in claude.prompts[1]
    assert claude.found[1] == "stops later"
    assert studio.engine.used == ["good = 3", "good = 3"]


def test_work_that_stops_twice_fails_the_step(studio: Studio) -> None:
    failed = studio.run(Artist("stops later", "stops later"))
    assert "no memory left" in failed.error
    assert studio.engine.used == []


def test_the_owner_sees_which_skills_worked(studio: Studio) -> None:
    studio.run(Artist("good = 1"))
    [entry] = skill_log.read(studio.engine.attempt)
    assert (entry["task"], entry["state"]) == ("build", "delivered")
    assert entry["delivered"] == "Added dust and warm light"
    assert entry["opened"] == ["blender-animation"]


def test_the_same_question_is_not_asked_twice(studio: Studio) -> None:
    studio.run(Artist("good = 1"))
    studio.store.fail(studio.store.start(studio.video, "preview"), "stopped")
    studio.again()
    claude = Artist()
    done = studio.run(claude)
    assert claude.prompts == []
    assert Path(done.output["scene"]["code"]).read_text() == "good = 1"


def test_claude_is_not_asked_when_the_apps_own_scenes_fail(studio: Studio) -> None:
    claude = Artist("good = 1")
    done = studio.run(claude, Engine(own_scenes_work=False))
    assert claude.prompts == []
    assert "soldier.zip" in done.error


@pytest.mark.parametrize("reason", [Paused("The app was closed"), PlanLimit("Limit reached")])
def test_the_work_goes_on_later(studio: Studio, reason) -> None:
    studio.run(Artist(reason))
    assert studio.store.step(studio.video, "preview").state == "waiting"
    assert studio.engine.used == []


def test_the_page_says_what_is_going_on(studio: Studio) -> None:
    studio.run(Artist("good = 1"))
    assert studio.engine.said == [
        "Checking the 3D parts of shot-01 before Claude starts",  # shot-02 has the same parts
        "Checking Claude's work: shot 1 of 2",
        "Checking Claude's work: shot 2 of 2",
    ]


def test_missing_skills_stop_the_step_with_an_explanation(studio, monkeypatch, tmp_path) -> None:
    def missing(*_):
        raise SkillError("Connect to the internet")

    monkeypatch.setattr("shorts_studio.scene_work._judged_with", missing)
    failed = studio.run(Artist("one"), Engine())
    assert failed.state == "failed"
    assert "Connect to the internet" in failed.error
