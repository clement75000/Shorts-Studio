"""The step that creates a concept, from the button to the ideas of its first video."""

import re
from contextlib import closing
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from test_dashboard import ADDRESS, SITE, click
from test_universe_step import proposal as universe
from test_universe_step import script  # noqa: F401 - stands for the skill's script

from shorts_studio import concept_step
from shorts_studio.concepts import PROMPTS, load_concept
from shorts_studio.dashboard.app import NEW_CONCEPT, create_app
from shorts_studio.database import open_database
from shorts_studio.demo import FUNCTIONS, demo_modules
from shorts_studio.fakes import fake_modules
from shorts_studio.neutral import words_of_one_story
from shorts_studio.paths import CONCEPTS
from shorts_studio.real_steps import real_functions
from shorts_studio.steps import CONCEPT_STEPS
from shorts_studio.store import NewConcept, NotAllowed, Store
from shorts_studio.stories import schema
from shorts_studio.worker import Worker

STEPS = ("idea", "fact_check", "script", "shot_list", "details")


def question(name: str) -> dict:
    return {"name": name, "question": f"Is it {name}?", "weight": 2}


def series(name: str = "Small Robots", **changes) -> dict:
    return {
        "name": name,
        "summary": "A clumsy robot discovers one everyday thing.",
        "why": "People like to laugh at a machine.",
        "look": "Round metal shapes in soft light.",
        "first_theme": "a robot meets a spoon",
        "kind": "invented",
        "shortest": 10,
        "longest": 20,
        "dialogue": True,
        "for_children": False,
        "style_guide": "## Light\n\n- One soft light.",
        "advice": {step: f"- Advice for {step}." for step in STEPS},
        "scoring": [question(name) for name in ("clear", "funny", "buildable", "original")],
        "examples": [{"title": f"Story {i}", "story": "It happens."} for i in range(3)],
        "others": [{"name": "Deep Sea", "idea": "Fish talk.", "why_not": "Seen before."}],
    } | changes


class Studio:
    """The real steps and pages, with a Claude that gives prepared answers."""

    def __init__(self, connection, folder: Path):
        self.folder, self.saved, self.universes = folder, folder / "concepts", folder / "universes"
        self.saved.mkdir()
        CONCEPTS.joinpath("tiny_stories").copy(self.saved / "tiny_stories")
        self.store, self.modules = Store(connection), fake_modules()
        self.restart()

    def restart(self) -> None:
        self.concepts = {"tiny_stories": load_concept(self.saved / "tiny_stories", self.universes)}
        functions = real_functions(self.concepts, self.universes, self.saved)
        self.worker = Worker(self.store, functions, self.modules, self.folder)
        app = create_app(
            self.folder / "studio.db",
            ADDRESS,
            self.concepts,
            lambda: True,
            existing=self.saved,
            universes_folder=self.universes,
        )
        self.browser = TestClient(app, base_url=SITE)

    @property
    def prompts(self) -> list[str]:
        return self.modules.claude.prompts

    def ask(self, wish: str = ""):
        return click(self.browser, "/videos", concept=NEW_CONCEPT, theme=wish)

    def run(self, *answers) -> None:
        self.modules.claude.answers.extend(answers)
        while self.worker.run_next():
            pass

    def latest(self, step: str = "concept", video: int = 1):
        return self.store.attempts(video, step)[-1]

    def decide(self, what: str, step: str = "concept", video: int = 1, **form):
        attempt = self.latest(step, video).id
        return click(self.browser, f"/videos/{video}/{step}/{what}", attempt=attempt, **form)


@pytest.fixture
def studio(tmp_path: Path):
    with closing(open_database(tmp_path / "studio.db")) as connection:
        yield Studio(connection, tmp_path)


# --- The proposal ---


def test_claude_proposes_a_concept_by_itself(studio: Studio) -> None:
    assert studio.ask().url.path == "/videos/1"
    studio.run(series())
    [prompt] = studio.prompts
    assert "Choose the series by yourself" in prompt
    assert "- Tiny Stories: Very short invented stories" in prompt  # to be different
    assert "# Page dramatic-construction" in prompt
    assert studio.store.step(1, "concept").state == "needs_approval"
    assert [path.name for path in studio.saved.iterdir()] == ["tiny_stories"]  # not saved yet
    page = studio.browser.get("/videos/1").text
    for shown in ("Concept: is this right?", "Small Robots", "Deep Sea", "Is it funny?"):
        assert shown in page
    assert "There is no fact check" in page
    assert " style=" not in page  # the browser would refuse it


def test_the_owner_can_say_what_they_want(studio: Studio) -> None:
    studio.ask("  a clumsy \n robot ")
    assert studio.store.project(1).title == "New concept: a clumsy robot"
    studio.run(series())
    assert "It wins over your own preferences:\na clumsy robot" in studio.prompts[0]
    assert "Choose the series by yourself" not in studio.prompts[0]


@pytest.mark.parametrize(
    ("bad", "said"),
    [
        ({"name": "Tiny Stories"}, "Tiny Stories is already used"),
        ({"name": "../.."}, "name must start with a letter"),
        ({"name": "x" * 41}, "at most 40 characters"),
        ({"summary": " "}, "summary is empty"),
        ({"style_guide": ""}, "style_guide is empty"),
        ({"advice": dict.fromkeys(STEPS, "")}, "advice for idea is empty"),
        ({"first_theme": "x" * 201}, "first_theme must have at most"),
        ({"shortest": 30}, "shortest and longest must be in order"),
        ({"longest": 500}, "shortest and longest must be in order"),
        ({"scoring": [question("clear")]}, "scoring needs 4 to 7 questions"),
        ({"scoring": [question("clear")] * 4}, "a different word"),
        ({"scoring": [question(n) | {"weight": 9} for n in "abcd"]}, "a weight of 1 to 3"),
        ({"examples": []}, "exactly 3 examples"),
        ({"look": "Togas in ancient Rome"}, "look names one time, place or story"),
    ],
)
def test_mistakes_go_back_to_claude(studio: Studio, bad, said) -> None:
    studio.ask()
    studio.run(series(**bad), series())
    assert said in studio.prompts[1]
    assert studio.latest().output["name"] == "Small Robots"


def test_it_stops_after_three_drafts(studio: Studio) -> None:
    studio.ask()
    studio.run(*[series(summary="")] * 4)
    assert len(studio.prompts) == 3
    assert "summary is empty" in studio.latest().error


def test_a_refusal_changes_the_proposal(studio: Studio) -> None:
    studio.ask("robots")
    studio.run(series())
    studio.decide("refuse", note="Take the fish")
    studio.run(series("Deep Sea"))
    assert "Take the fish" in studio.prompts[1]
    assert "Small Robots" in studio.prompts[1]
    assert studio.latest().output["name"] == "Deep Sea"
    assert studio.store.notes_to_learn() == []  # a wish about the series is never a lesson


@pytest.mark.parametrize(("kind", "checked"), [("real", True), ("invented", False)])
def test_real_events_always_get_the_fact_check(studio: Studio, kind, checked) -> None:
    studio.ask()
    studio.run(series(kind=kind))
    made = studio.latest().output
    assert ("fact_check" in made["steps"]) is checked
    concept = load_concept(Path(made["folder"]), studio.universes)
    assert concept.real_events is checked
    assert concept.kit.neutral
    assert "countdown" not in str(schema(concept))  # it has none


def test_difficult_texts_survive_the_files(studio: Studio) -> None:
    summary = 'A "robot" costs $5 and $title, in C:\\new\u007f,\nor é 🤖'
    studio.ask()
    studio.run(series(summary=summary, advice={step: "- Pay $theme, $$ or {x}." for step in STEPS}))
    concept = load_concept(Path(studio.latest().output["folder"]), studio.universes)
    assert concept.summary == 'A "robot" costs $5 and $title, in C:\\new, or é 🤖'
    text = concept.prompt("idea", theme="spoons", shortest=1, longest=2)
    assert "Theme chosen by the owner: spoons" in text
    assert "costs $5 and $title" in text
    assert "- Pay $theme, $$ or {x}." in text


def test_the_starts_of_the_prompts_use_every_name() -> None:
    for step, names in PROMPTS.items():
        assert set(re.findall(r"\$([a-z_]+)", concept_step.HEADS[step])) == set(names)
        assert words_of_one_story(concept_step.HEADS[step]) == []


# --- After the approval ---


def test_the_whole_way_to_the_first_stories(studio: Studio) -> None:
    studio.ask()
    studio.run(series())
    page = studio.decide("approve").text
    assert "Market study: next in line" in page
    project = studio.store.project(1)
    assert (project.concept, project.theme) == ("small_robots", "a robot meets a spoon")
    names = [step.name for step in studio.store.steps(1)]
    assert names == ["concept", *(step for step in CONCEPT_STEPS if step != "fact_check")]
    studio.run(universe("Ember"))
    assert sorted(path.name for path in studio.saved.iterdir()) == ["small_robots", "tiny_stories"]
    assert "THE SERIES: Small Robots" in studio.prompts[1]
    assert "Small Robots" in studio.browser.get("/").text  # in the list, without a restart
    studio.decide("approve", "universe")
    studio.run()  # the idea step has no answer, but it was asked
    assert studio.concepts["small_robots"].universe.name == "Ember"
    assert "Theme chosen by the owner: a robot meets a spoon" in studio.prompts[-1]
    assert "- Advice for idea." in studio.prompts[-1]


def test_a_restart_after_the_approval_loses_nothing(studio: Studio) -> None:
    studio.ask()
    studio.run(series())
    studio.decide("approve")
    studio.restart()
    studio.run()
    assert "small_robots" in studio.concepts
    studio.concepts.clear()  # stopped between the copy and the end of the step
    studio.store.retry(1, "market_study")
    studio.run()
    assert "small_robots" in studio.concepts


def test_a_cut_copy_is_never_used(studio: Studio, monkeypatch) -> None:
    studio.ask()
    studio.run(series())
    studio.decide("approve")

    def cut(_source, target):
        Path(target).mkdir()
        raise OSError("The disk is full")

    with monkeypatch.context() as patch:
        patch.setattr(concept_step.shutil, "copytree", cut)
        studio.run()
    assert "The disk is full" in studio.latest("market_study").error
    assert [path.name for path in studio.saved.iterdir()] == ["tiny_stories"]


def test_a_name_taken_in_the_meantime_is_refused(studio: Studio) -> None:
    studio.ask()
    studio.run(series())
    mine = studio.saved / "small_robots"
    mine.mkdir()
    refused = studio.decide("approve")
    assert refused.status_code == 409
    assert "Ask Claude for another name" in refused.text
    assert list(mine.iterdir()) == []
    assert studio.store.project(1).concept == ""


def test_an_approved_concept_is_not_made_again(studio: Studio) -> None:
    studio.ask()
    studio.run(series())
    studio.decide("approve")
    refused = click(studio.browser, "/videos/1/concept/retry")
    assert refused.status_code == 409
    assert "other videos may already use it" in refused.text


def test_an_old_page_cannot_approve(studio: Studio) -> None:
    studio.ask()
    studio.run(series())
    old = studio.latest().id
    studio.decide("refuse", note="Fish")
    studio.run(series("Deep Sea"))
    assert click(studio.browser, "/videos/1/concept/approve", attempt=old).status_code == 409
    assert [step.name for step in studio.store.steps(1)] == ["concept"]


def test_only_a_new_concept_can_give_steps(studio: Studio) -> None:
    studio.ask()
    studio.run(series())
    attempt = studio.latest().id
    with pytest.raises(NotAllowed):
        studio.store.approve(1, "concept", attempt)
    with pytest.raises(ValueError, match="order"):
        studio.store.approve(1, "concept", attempt, adopts=NewConcept("x", "X", "x", ["concept"]))
    assert studio.store.step(1, "concept").state == "needs_approval"  # nothing half done


# --- The button ---


def test_one_proposal_at_a_time(studio: Studio) -> None:
    studio.ask("robots")
    refused = studio.ask("fish")
    assert refused.status_code == 409
    assert "Decide about the concept in “New concept: robots” first" in refused.text


def test_only_a_new_concept_may_have_no_theme(studio: Studio) -> None:
    refused = click(studio.browser, "/videos", concept="tiny_stories", theme=" ")
    assert refused.status_code == 409
    assert studio.ask("x" * 201).status_code == 409
    page = studio.browser.get("/").text
    assert ">New concept</option>" in page
    assert "/static/new-video.js" in page


def test_the_button_is_protected(studio: Studio) -> None:
    form = {"concept": NEW_CONCEPT, "theme": ""}
    assert studio.browser.post("/videos", data=form).status_code == 403
    assert studio.store.projects() == []


def test_the_texts_of_claude_are_never_html(studio: Studio) -> None:
    bad = "<script>alert(1)</script>"
    studio.ask()
    studio.run(series(why=bad, look=bad, style_guide=bad, advice=dict.fromkeys(STEPS, bad)))
    page = studio.browser.get("/videos/1").text
    assert bad not in page
    assert page.count("&lt;script&gt;") >= 4


def test_the_demo_shows_it(tmp_path: Path) -> None:
    with closing(open_database(tmp_path / "studio.db")) as connection:
        store = Store(connection)
        app = create_app(tmp_path / "studio.db", ADDRESS, {}, lambda: True, demo=True)
        browser = TestClient(app, base_url=SITE)
        click(browser, "/videos", concept=NEW_CONCEPT, theme="")
        worker = Worker(store, FUNCTIONS, demo_modules(), tmp_path)
        worker.run_next()
        assert "Pretend series" in browser.get("/videos/1").text
        attempt = store.attempts(1, "concept")[-1].id
        click(browser, "/videos/1/concept/approve", attempt=attempt)
        while worker.run_next():
            pass
        assert store.step(1, "universe").state == "needs_approval"


def test_a_concept_cannot_ask_for_this_step(tmp_path: Path) -> None:
    folder = CONCEPTS.joinpath("tiny_stories").copy(tmp_path / "tiny_stories")
    settings = folder / "concept.toml"
    text = settings.read_text(encoding="utf-8").replace("steps = [", 'steps = [\n  "concept",')
    settings.write_text(text, encoding="utf-8")
    with pytest.raises(concept_step.ConceptError, match="only creates new concepts"):
        load_concept(folder, tmp_path)
