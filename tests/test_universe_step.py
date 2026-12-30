"""The step that creates the universe of a concept. A pretend script stands for the skill's own."""

import json
import re
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from test_dashboard import ADDRESS, SITE, click
from test_universe import write_universe

from shorts_studio import universe_step, universe_tool
from shorts_studio.concepts import load_concept
from shorts_studio.dashboard.app import create_app
from shorts_studio.database import open_database
from shorts_studio.demo import FUNCTIONS, add_demo_video, demo_modules
from shorts_studio.fakes import fake_modules
from shorts_studio.modules import PlanLimit
from shorts_studio.paths import CONCEPTS
from shorts_studio.real_steps import real_functions
from shorts_studio.store import Store
from shorts_studio.universe import FORMAT, PACKAGES
from shorts_studio.universe_tool import ToolError
from shorts_studio.worker import Worker

ROME = CONCEPTS / "last_60_seconds"
MARBLES = Path(__file__).parent / "concepts" / "marble_race"
ID = "last-60-seconds"


def universe(name: str = "Ember", **changes) -> dict:
    return {
        "name": name,
        "identity": {"premise": f"The premise of {name}", "concept": "Light runs out"},
        "anchors": {
            "light": {"level": "essential", "rule": "One light, always low"},
            "dust": {"level": "supporting", "rule": "Dust moves up"},
        },
        "variables": {"hour": {"rule": "The hour is free"}},
        "visual": {
            "style": "Warm and dark",
            "color": {"palette": {"ember": {"hex": "#8E2F2A", "role": "accent"}}},
        },
        "forbidden": {"neon": {"rule": "No neon"}},
    } | changes


def proposal(name: str = "Ember", records=(), **changes) -> dict:
    return {
        "universe": json.dumps(universe(name, **changes)),
        "records": list(records),
        "why": "Viewers know the low light.",
        "others": [{"name": "Tide", "law": "All floats", "why_not": "Seen before"}],
    }


@pytest.fixture(autouse=True)
def script(monkeypatch: pytest.MonkeyPatch):
    """Does what the skill's script does, without Node."""

    def run(command: str, folder: str, *options: str) -> tuple[int, str]:
        path = Path(folder) / "universe.json"
        record = json.loads(path.read_text(encoding="utf-8"))
        if command == "check":
            said = ["warning  universe: a remark"]
            said += ["warning  universe: still to write: name"] * (record["name"] == "TODO")
            said += ["error    universe: no essential anchor"] * (not record["anchors"])
            return int("error" in said[-1]), "\n".join([*said, "0 error(s), and so on"])
        if command == "release":
            path.write_text(json.dumps(record | {"version": "1.0.0"}), encoding="utf-8")
        else:
            work, name = options[1], options[-1]
            about = {"id": record["id"], "version": "1.0.0", "released": True, "digest": "a"}
            package = {"format": FORMAT, "client": work, "universe": about}
            (Path(folder) / "contexts").mkdir(exist_ok=True)
            target = Path(folder) / "contexts" / f"{name}.json"
            target.write_text(json.dumps(package), encoding="utf-8")
        return 0, ""

    monkeypatch.setattr(universe_tool, "_run", run)
    monkeypatch.setattr(universe_tool, "check_node", lambda: "node")


class Studio:
    """The real steps of one concept, with a Claude that gives prepared answers."""

    def __init__(self, connection, folder: Path, source: Path = ROME):
        self.universes = folder / "universes"
        concept = load_concept(source, self.universes)
        self.id, self.steps = concept.id, concept.steps
        self.concepts = {concept.id: concept}
        self.store, self.modules = Store(connection), fake_modules()
        functions = real_functions(self.concepts, self.universes)
        self.worker = Worker(self.store, functions, self.modules, folder)
        self.app = create_app(folder / "studio.db", ADDRESS, self.concepts, lambda: True)

    @property
    def prompts(self) -> list[str]:
        return self.modules.claude.prompts

    def new(self) -> int:
        return self.store.create_project(self.id, "Rome", self.steps, theme="ancient Rome")

    def run(self, *answers) -> None:
        self.modules.claude.answers.extend(answers)
        while self.worker.run_next():
            pass

    def latest(self, video: int):
        return self.store.attempts(video, "universe")[-1]

    def approve(self, video: int) -> None:
        self.store.approve(video, "universe", self.latest(video).id)


@pytest.fixture
def studio(tmp_path: Path):
    with closing(open_database(tmp_path / "studio.db")) as connection:
        yield Studio(connection, tmp_path)


# --- The proposal ---


def test_claude_proposes_a_universe_and_the_owner_decides(studio: Studio) -> None:
    video = studio.new()
    studio.run(proposal())
    made = studio.latest(video).output
    assert studio.store.step(video, "universe").state == "needs_approval"
    assert (made["name"], made["version"], made["law"]) == ("Ember", "1.0.0", "Light runs out")
    assert made["anchors"] == ["One light, always low"]  # the essential ones
    assert made["palette"] == [{"name": "ember", "hex": "#8E2F2A", "role": "accent"}]
    assert made["advice"] == ["universe: a remark"]
    assert not studio.universes.exists()  # nothing is used before the approval
    [prompt] = studio.prompts
    assert "# Page universe-identity" in prompt
    assert "Pretend schemas/universe.schema.json" in prompt
    assert "ABOUT REAL EVENTS" in prompt
    assert "only as an example: ancient Rome" in prompt


@pytest.mark.parametrize(
    ("bad", "said"),
    [
        (proposal(anchors={}), "no essential anchor"),
        (proposal("TODO"), "still to write: name"),
        (proposal() | {"universe": "not JSON"}, "universe is not a JSON object"),
        (proposal() | {"universe": "[]"}, "universe is not a JSON object"),
        (
            proposal(records=[{"kind": "characters", "id": "cesar", "json": "{}"}]),
            "records must be empty",
        ),
    ],
)
def test_mistakes_go_back_to_claude(studio: Studio, bad, said) -> None:
    video = studio.new()
    studio.run(bad, proposal())
    assert studio.latest(video).output["name"] == "Ember"
    assert said in studio.prompts[1]
    assert bad["universe"] in studio.prompts[1]


def test_it_stops_after_three_drafts(studio: Studio) -> None:
    video = studio.new()
    studio.run(*[proposal(anchors={})] * 4)
    assert len(studio.prompts) == 3
    assert "no essential anchor" in studio.latest(video).error


def test_a_refusal_changes_the_last_universe(studio: Studio) -> None:
    video = studio.new()
    studio.run(proposal())
    studio.store.reject(video, "universe", studio.latest(video).id, "Colder, please")
    studio.store.retry(video, "universe")
    studio.run(proposal("Frost"))
    assert "Colder, please" in studio.prompts[1]
    assert "The premise of Ember" in studio.prompts[1]
    assert studio.latest(video).output["name"] == "Frost"


CARTOON = {
    "changed": True,
    "style": "stylized",
    "look": "A bright cartoon",
    "guide": "## People\n\nBig heads",
}
SAME = {"changed": False, "style": "stylized", "look": "", "guide": ""}


@pytest.fixture
def realistic(tmp_path: Path):
    """A series that its settings call realistic, and a refused universe."""
    source = ROME.copy(tmp_path / "last_60_seconds")
    settings = source / "concept.toml"
    text = settings.read_text(encoding="utf-8").replace('"stylized" #', '"realistic" #')
    settings.write_text(text, encoding="utf-8")
    guide = source / "art_direction" / "realistic.md"
    guide.write_text("Never a cartoon", encoding="utf-8")
    with closing(open_database(tmp_path / "studio.db")) as connection:
        studio = Studio(connection, tmp_path, source)
        studio.new()
        studio.run(proposal())
        refuse(studio, "Cartoon style")
        yield studio


def refuse(studio: Studio, note: str) -> None:
    studio.store.reject(1, "universe", studio.latest(1).id, note)
    studio.store.retry(1, "universe")


def test_a_refused_style_changes_the_whole_series(realistic: Studio) -> None:
    realistic.run(proposal("Toon") | {"new_look": CARTOON})
    prompt = realistic.prompts[1]
    assert "It wins over the look, the style guide and the refused universe" in prompt
    assert prompt.index("Never a cartoon") < prompt.index("Cartoon style")
    assert realistic.concepts[realistic.id].style == "realistic"  # nothing before the approval
    realistic.approve(1)
    realistic.run()
    concept = realistic.concepts[realistic.id]
    assert (concept.style, concept.look) == ("stylized", "A bright cartoon")
    assert "Big heads" in concept.style_guide
    assert "Never a cartoon" not in concept.style_guide
    # The same after a restart.
    assert load_concept(concept.folder, realistic.universes).style == "stylized"


def test_a_later_note_keeps_the_new_style(realistic: Studio) -> None:
    realistic.run(proposal("Toon") | {"new_look": CARTOON})
    refuse(realistic, "Darker")
    realistic.run(proposal("Night") | {"new_look": SAME})
    assert "A bright cartoon" in realistic.prompts[2]
    assert "Never a cartoon" not in realistic.prompts[2]
    realistic.approve(1)
    realistic.run()
    assert realistic.concepts[realistic.id].style == "stylized"


def test_a_note_about_something_else_keeps_the_settings(realistic: Studio) -> None:
    realistic.run(proposal("Frost") | {"new_look": SAME})
    assert "new_look" not in realistic.latest(1).output
    realistic.approve(1)
    realistic.run()
    assert "Never a cartoon" in realistic.concepts[realistic.id].style_guide


def test_a_new_style_without_words_goes_back_to_claude(realistic: Studio) -> None:
    empty = {"new_look": CARTOON | {"guide": " "}}
    realistic.run(proposal() | empty, proposal() | {"new_look": CARTOON})
    assert "its look and its guide cannot be empty" in realistic.prompts[2]
    assert realistic.latest(1).output["new_look"]["look"] == "A bright cartoon"


def test_the_plan_limit_does_not_lose_the_note(realistic: Studio) -> None:
    until = datetime.now(UTC) - timedelta(minutes=1)
    realistic.run(PlanLimit("The plan is full", until), proposal() | {"new_look": CARTOON})
    assert realistic.latest(1).number == 3
    assert "Cartoon style" in realistic.prompts[2]


def test_the_owner_sees_the_new_style(realistic: Studio) -> None:
    realistic.run(proposal("Toon") | {"new_look": CARTOON})
    with TestClient(realistic.app, base_url=SITE) as browser:
        page = browser.get("/videos/1").text
    assert "New style of the series" in page
    assert "A bright cartoon" in page


def test_invented_series_may_have_characters(tmp_path: Path) -> None:
    source = MARBLES.copy(tmp_path / "marble_race")
    settings = source / "concept.toml"
    text = settings.read_text(encoding="utf-8")
    text = text.replace('"market_study",', '"market_study", "universe",')
    settings.write_text(text, encoding="utf-8")
    marble = {"kind": "characters", "id": "red", "json": '{"name": "Red"}'}
    with closing(open_database(tmp_path / "studio.db")) as connection:
        studio = Studio(connection, tmp_path, source)
        video = studio.new()
        studio.run(proposal(records=[marble | {"id": "../red"}]), proposal(records=[marble]))
        assert "needs an id" in studio.prompts[1]
        assert "ABOUT REAL EVENTS" not in studio.prompts[0]
        folder = Path(studio.latest(video).output["folder"])
    record = json.loads((folder / "characters" / "red.json").read_text(encoding="utf-8"))
    assert record == {"name": "Red", "id": "red", "status": "approved"}


def test_without_node_claude_is_not_asked(studio: Studio, monkeypatch) -> None:
    def missing():
        raise ToolError("Node.js is not installed")

    monkeypatch.setattr(universe_tool, "check_node", missing)
    video = studio.new()
    studio.run(proposal())
    assert "Node.js is not installed" in studio.latest(video).error
    assert studio.prompts == []


# --- After the approval ---


def test_an_approved_universe_is_used_at_once(studio: Studio) -> None:
    video = studio.new()
    studio.run(proposal())
    studio.approve(video)
    studio.run()  # the idea step has no answer, but it was asked
    assert [path.name for path in studio.universes.iterdir()] == [ID]
    assert studio.concepts[studio.id].universe.name == "Ember"  # without a restart
    assert "THE UNIVERSE: Ember" in studio.prompts[-1]


def test_an_installed_universe_is_never_replaced(studio: Studio) -> None:
    video = studio.new()
    studio.run(proposal())
    studio.approve(video)
    studio.run()
    before = (studio.universes / ID / "universe.json").read_bytes()
    asked = len(studio.prompts)
    studio.store.retry(video, "universe")
    studio.run(proposal("Frost"))
    assert len(studio.prompts) == asked
    assert "already exists" in studio.latest(video).output["why"]
    studio.approve(video)
    studio.run()
    assert (studio.universes / ID / "universe.json").read_bytes() == before


def test_a_cut_copy_is_never_used(studio: Studio, monkeypatch) -> None:
    video = studio.new()
    studio.run(proposal())
    studio.approve(video)

    def cut(_source, target):
        Path(target).mkdir()
        raise OSError("The disk is full")

    with monkeypatch.context() as patch:
        patch.setattr(universe_step.shutil, "copytree", cut)
        studio.run()
    assert "The disk is full" in studio.store.attempts(video, "idea")[-1].error
    assert list(studio.universes.iterdir()) == []
    studio.store.retry(video, "idea")
    studio.run()
    assert studio.concepts[studio.id].universe.name == "Ember"


# --- New videos ---


def test_only_the_first_video_creates_the_universe(studio: Studio) -> None:
    with TestClient(studio.app, base_url=SITE) as browser:
        form = {"concept": studio.id, "theme": "Pompeii"}
        assert click(browser, "/videos", **form).status_code == 200
        refused = click(browser, "/videos", **form)
        assert refused.status_code == 409
        assert "Approve the universe in the video “Pompeii” first" in refused.text
        studio.run(proposal())
        page = click(browser, "/videos/1/universe/approve", attempt=studio.latest(1).id).text
        assert "Idea: next in line" in page
        studio.run()
        assert click(browser, "/videos", **form).status_code == 200
    assert "universe" in [step.name for step in studio.store.steps(1)]
    assert "universe" not in [step.name for step in studio.store.steps(2)]


def test_a_universe_with_the_name_of_the_concept_is_found(tmp_path: Path) -> None:
    write_universe(tmp_path / ID)
    assert load_concept(ROME, tmp_path).universe.name == "Harbor"


def test_the_page_shows_the_universe(tmp_path: Path) -> None:
    with closing(open_database(tmp_path / "studio.db")) as connection:
        store = Store(connection)
        video = add_demo_video(store)
        worker = Worker(store, FUNCTIONS, demo_modules(), tmp_path)
        while worker.run_next():
            pass
        app = create_app(tmp_path / "studio.db", ADDRESS, {}, lambda: True)
        with TestClient(app, base_url=SITE) as browser:
            page = browser.get(f"/videos/{video}").text
    assert "Universe: is this right?" in page
    assert 'fill="#8E2F2A"' in page
    assert "Directions not chosen" in page
    assert " style=" not in page  # the browser would refuse it


# --- The skill's script ---


def test_the_tool_reads_what_the_script_says(tmp_path: Path, monkeypatch) -> None:
    said = "warning  characters/a: no approved reference picture; words\nerror    universe: bad\n"
    monkeypatch.setattr(universe_tool, "_run", lambda *_: (1, said))
    assert universe_tool.check(tmp_path) == (["universe: bad"], [])
    monkeypatch.setattr(universe_tool, "_run", lambda *_: (1, "It crashed"))
    with pytest.raises(ToolError, match="It crashed"):
        universe_tool.check(tmp_path)
    with pytest.raises(ToolError, match="It crashed"):
        universe_tool.publish(tmp_path, "x")


def test_the_packages_are_those_that_the_app_reads(tmp_path: Path, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(universe_tool, "_run", lambda *given: (calls.append(given), (0, ""))[1])
    monkeypatch.setattr(universe_tool, "load_universe", lambda folder: folder)
    universe_tool.publish(tmp_path, "First")
    saved = [call[-1] for call in calls if call[0] == "extract"]
    assert saved == [f"series-{work}" for work in PACKAGES]
    assert all(re.search("--characters all --locations all", " ".join(c)) for c in calls[1:])
