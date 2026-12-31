import shutil
from contextlib import closing
from pathlib import Path

import pytest
from library import CONCEPTS, NO_UNIVERSES

from shorts_studio import folders
from shorts_studio.cli import main
from shorts_studio.concepts import ConceptError, load_concept, load_concepts
from shorts_studio.database import open_database
from shorts_studio.demo import FUNCTIONS, demo_modules
from shorts_studio.steps import CONCEPT_STEPS
from shorts_studio.store import Store
from shorts_studio.worker import Worker

RACE = Path(__file__).parent / "concepts" / "marble_race"


@pytest.fixture
def race(tmp_path: Path) -> Path:
    """A copy of the marble race that a test can break."""
    return shutil.copytree(RACE, tmp_path / "marble_race")


def change(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def test_all_the_apps_concepts_are_valid() -> None:
    concepts, problems = load_concepts(CONCEPTS, NO_UNIVERSES)
    assert problems == []
    assert "last_60_seconds" in concepts


def test_last_60_seconds() -> None:
    concept = load_concept(CONCEPTS / "last_60_seconds", NO_UNIVERSES)
    assert concept.name == "Last 60 Seconds"
    assert concept.steps == CONCEPT_STEPS
    assert (concept.shortest, concept.longest) == (15, 35)
    assert (concept.width, concept.height) == (1080, 1920)
    assert {c.name for c in concept.scoring} >= {"countdown", "sources", "gentle"}


def test_marble_race_goes_through_the_same_pipeline(tmp_path: Path) -> None:
    race = load_concept(RACE, NO_UNIVERSES)
    assert not {"fact_check", "script", "voice"} & set(race.steps)
    # Without a voice, the shot length comes from the concept.
    shots = {"shots": [{"name": "race", "seconds": race.shortest / 20}]}
    functions = FUNCTIONS | {"shot_list": lambda job: shots}
    with closing(open_database(tmp_path / "studio.db")) as connection:
        store = Store(connection)
        worker = Worker(store, functions, demo_modules(), tmp_path)
        video = store.create_project(race.id, "First race", race.steps)
        while step := store.current_step(video):
            if step.state == "needs_approval":
                store.approve(video, step.name, store.attempt_to_approve(video, step.name).id)
            else:
                assert worker.run_next(), step
                assert store.attempts(video, step.name)[-1].error is None
        assert store.attempts(video, "publish")[-1].output == {"youtube_id": "fake-1"}


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        ('name = "Marble race"', "", "name is missing"),
        ('name = "Marble race"', 'name = " "', "name is empty"),
        ('name = "Marble race"', "name = 3", "name must be text in quotes"),
        ('name = "Marble race"', "name = Marble race", "cannot be read"),
        ('name = "Marble race"', 'name = "Race"\ncolour = "red"', "unknown setting: colour"),
        ("shortest = 20", 'shortest = "20"', r"\[length\]: shortest must be a whole number"),
        ("shortest = 20", "shortest = true", "shortest must be a whole number"),
        ("shortest = 20", "shortest = 0", "at least 1"),
        ("shortest = 20", "shortest = 40", "must not pass longest"),
        ("longest = 30", "longest = 181", "must not pass 180"),
        ("longest = 30", "longest = 30\nmiddle = 25", "unknown setting: middle"),
        ("width = 1080", "width = 1920", "taller than it is wide"),
        ("width = 1080", "width = 1081", "even numbers"),
        ('  "idea",\n', "", "required: idea"),
        ('  "final_approval",\n', "", "final approval"),
        ('  "preview",\n', "", "required: preview"),
        ('  "shot_list",\n', '  "voice",\n  "shot_list",\n', "needs the script"),
        ('  "edit",\n', '  "edti",\n', "Unknown steps: edti"),
        ('  "edit",\n', "  5,\n", "names in quotes"),
        ('  "idea",\n  "shot_list",\n', '  "shot_list",\n  "idea",\n', "order"),
    ],
)
def test_mistakes_are_explained(race: Path, old: str, new: str, problem: str) -> None:
    change(race / "concept.toml", old, new)
    with pytest.raises(ConceptError, match=problem) as error:
        load_concept(race, NO_UNIVERSES)
    assert "marble_race/concept.toml" in str(error.value)


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("", "at least one question"),
        ("suspense = 3", "must be a section"),
        ('[suspense]\nquestion = "Why?"', "weight is missing"),
        ('[suspense]\nquestion = "Why?"\nweight = 0.5', "whole number"),
    ],
)
def test_mistakes_in_the_scoring_are_explained(race: Path, text: str, problem: str) -> None:
    (race / "scoring.toml").write_text(text, encoding="utf-8")
    with pytest.raises(ConceptError, match=f"scoring.toml.*{problem}"):
        load_concept(race, NO_UNIVERSES)


def test_one_broken_concept_does_not_stop_the_others(race: Path) -> None:
    (race.parent / "Bad Name").mkdir()
    (race.parent / "empty").mkdir()
    (race.parent / ".hidden").mkdir()
    (race.parent / "notes.txt").touch()
    concepts, problems = load_concepts(race.parent, NO_UNIVERSES)
    assert list(concepts) == ["marble_race"]
    assert len(problems) == 2
    assert any("Bad Name" in problem for problem in problems)
    assert any("empty/concept.toml: this file is missing" in problem for problem in problems)


def test_missing_folder_is_a_problem(tmp_path: Path) -> None:
    concepts, [problem] = load_concepts(tmp_path / "nowhere", NO_UNIVERSES)
    assert concepts == {}
    assert "does not exist" in problem


def test_concepts_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    shutil.copytree(CONCEPTS / "last_60_seconds", tmp_path / "concepts" / "last_60_seconds")
    folders.save(folders.Choice(str(tmp_path)))
    assert main(["concepts"]) == 0
    shown = capsys.readouterr().out
    assert "Last 60 Seconds" in shown
    assert "15 to 35 seconds" in shown
