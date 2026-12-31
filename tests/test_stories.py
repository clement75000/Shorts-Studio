from contextlib import closing
from copy import deepcopy
from pathlib import Path

import pytest
from library import CONCEPTS, NO_UNIVERSES

from shorts_studio.concepts import Concept, ConceptError, load_concept
from shorts_studio.database import MIGRATIONS, open_database
from shorts_studio.fakes import fake_modules
from shorts_studio.real_steps import NotConnected, real_functions
from shorts_studio.store import Store
from shorts_studio.stories import TEXTS, BadAnswer, schema, score
from shorts_studio.worker import Worker

CONCEPT = load_concept(CONCEPTS / "last_60_seconds", NO_UNIVERSES)
STEPS = [step for step in CONCEPT.steps if step != "universe"]  # as for a later video


def idea(title: str, mark: int = 5, **marks: int) -> dict:
    all_marks = {c.name: marks.get(c.name, mark) for c in CONCEPT.scoring}
    return {name: f"About {title}" for name in TEXTS} | {
        "title": title,
        "marks": {name: {"mark": value, "reason": "Because"} for name, value in all_marks.items()},
    }


def answer(*titles: str) -> dict:
    return {"ideas": [idea(title) for title in titles]}


class Studio:
    """The real steps, with a Claude that gives prepared answers."""

    def __init__(self, connection, folder: Path):
        self.store = Store(connection)
        self.modules = fake_modules()
        functions = real_functions({CONCEPT.id: CONCEPT})
        self.worker = Worker(self.store, functions, self.modules, folder)

    @property
    def prompts(self) -> list[str]:
        return self.modules.claude.prompts

    def new(self, theme: str) -> int:
        return self.store.create_project(CONCEPT.id, theme, STEPS, theme=theme)

    def suggest(self, video: int, given) -> None:
        self.modules.claude.answers.append(given)
        while self.worker.run_next():
            pass

    def ideas(self, video: int):
        return self.store.attempts(video, "idea")[-1]


@pytest.fixture
def studio(tmp_path: Path):
    with closing(open_database(tmp_path / "studio.db")) as connection:
        yield Studio(connection, tmp_path)


def test_theme_becomes_scored_ideas(studio: Studio) -> None:
    video = studio.new("ancient Rome")
    studio.suggest(video, answer("Pompeii", "The Ides of March"))
    assert studio.store.step(video, "idea").state == "needs_approval"
    ideas = studio.ideas(video).output["ideas"]
    assert [i["title"] for i in ideas] == ["Pompeii", "The Ides of March"]
    [prompt] = studio.prompts
    assert "ancient Rome" in prompt
    assert "15 to 35 seconds" in prompt
    assert "Never invent facts" in prompt
    assert all(criterion.question in prompt for criterion in CONCEPT.scoring)
    assert "$" not in prompt
    assert "Videos already chosen" not in prompt


def test_weights_decide_the_score_and_the_order() -> None:
    good_countdown = idea("Countdown", 0, countdown=10)  # weight 3
    gentle = idea("Gentle", 0, gentle=10)  # weight 2
    scored = score({"ideas": [gentle, good_countdown]}, CONCEPT.scoring)
    assert [(i["title"], i["score"]) for i in scored] == [("Countdown", 20), ("Gentle", 13)]
    assert score({"ideas": [idea("Perfect", 10)]}, CONCEPT.scoring)[0]["score"] == 100


def test_refusal_brings_different_ideas(studio: Studio) -> None:
    video = studio.new("ancient Rome")
    studio.suggest(video, answer("Pompeii"))
    studio.store.reject(video, "idea", studio.ideas(video).id, "Something at sea")
    studio.store.retry(video, "idea")
    studio.suggest(video, answer("Actium"))
    assert "asked for:\nSomething at sea" in studio.prompts[-1]
    assert "already suggested to the owner:\n- Pompeii" in studio.prompts[-1]


def test_lessons_reach_claude(studio: Studio) -> None:
    video = studio.new("ancient Rome")
    studio.store.add_lesson(studio.store.project(video).concept, "idea", "Prefer few people")
    studio.suggest(video, answer("Pompeii"))
    assert "- Prefer few people" in studio.prompts[-1]


def test_stories_of_other_videos_are_avoided(studio: Studio) -> None:
    first = studio.new("ancient Rome")
    studio.suggest(first, answer("Pompeii"))
    studio.store.approve(
        first, "idea", studio.ideas(first).id, choice=0, new_title="The last minute of Pompeii"
    )
    while studio.worker.run_next():
        pass
    unfinished = studio.new("only a theme")
    studio.suggest(unfinished, answer("Something"))
    assert "already chosen:\n- The last minute of Pompeii" in studio.prompts[-1]
    second = studio.new("volcanoes")
    studio.suggest(second, answer("Krakatoa"))
    assert "only a theme" not in studio.prompts[-1]


def broken(change) -> dict:
    given = deepcopy(answer("Pompeii", "Actium"))
    change(given["ideas"][0])
    return given


@pytest.mark.parametrize(
    "given",
    [
        None,
        {},
        {"ideas": []},
        {"ideas": ["Pompeii"]},
        broken(lambda i: i.pop("caution")),
        broken(lambda i: i.update(title=" ")),
        broken(lambda i: i.update(title="ACTIUM")),
        broken(lambda i: i["marks"].pop("sources")),
        broken(lambda i: i["marks"]["sources"].update(mark=11)),
        broken(lambda i: i["marks"]["sources"].update(mark=True)),
        broken(lambda i: i["marks"]["sources"].update(reason="")),
    ],
)
def test_incomplete_answers_are_refused(given) -> None:
    with pytest.raises(BadAnswer, match="Try again"):
        score(given, CONCEPT.scoring)


def test_bad_answer_fails_the_step_and_can_be_retried(studio: Studio) -> None:
    video = studio.new("ancient Rome")
    studio.suggest(video, {"ideas": []})
    assert studio.store.step(video, "idea").state == "failed"
    studio.store.retry(video, "idea")
    studio.suggest(video, answer("Pompeii"))
    assert studio.store.step(video, "idea").state == "needs_approval"


def test_claude_is_told_every_question() -> None:
    item = schema(CONCEPT)["properties"]["ideas"]["items"]
    assert set(item["required"]) == {*TEXTS, "marks"}
    assert set(item["properties"]["marks"]["required"]) == {c.name for c in CONCEPT.scoring}


def test_missing_concept_and_tool_are_explained(studio: Studio) -> None:
    gone = studio.store.create_project("gone", "Old", STEPS, theme="Old")
    while studio.worker.run_next():
        pass
    assert "concept gone is missing" in studio.ideas(gone).error
    with pytest.raises(NotImplementedError, match="Blender is not connected"):
        NotConnected("Blender").render()


def test_prompt_mistakes_are_explained(tmp_path: Path) -> None:
    (tmp_path / "prompts").mkdir()
    concept = CONCEPT.__class__(**{**vars(CONCEPT), "folder": tmp_path})
    with pytest.raises(ConceptError, match="idea.md: this file is missing"):
        concept.prompt("idea", theme="x")
    path = tmp_path / "prompts" / "idea.md"
    path.write_text("About $topic", encoding="utf-8")
    with pytest.raises(ConceptError, match=r"\$topic is not one of: \$theme"):
        concept.prompt("idea", theme="x")
    path.write_text("Costs 5$ in $theme", encoding="utf-8")
    with pytest.raises(ConceptError, match="write \\$\\$"):
        concept.prompt("idea", theme="x")


def test_older_database_keeps_its_videos(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "studio.db"
    monkeypatch.setattr("shorts_studio.database.MIGRATIONS", MIGRATIONS[:1])
    with closing(open_database(path)) as old:
        old.execute(
            "INSERT INTO projects (concept, title, language, created_at)"
            " VALUES ('last_60_seconds', 'Old video', 'en', '')"
        )
    monkeypatch.undo()
    with closing(open_database(path)) as connection:
        [project] = Store(connection).projects()
    assert (project.title, project.theme) == ("Old video", "")


def test_the_universe_reaches_claude(studio: Studio, monkeypatch) -> None:
    monkeypatch.setattr(Concept, "world", lambda self, work: f"WORLD {work}")
    studio.suggest(studio.new("ancient Rome"), answer("Pompeii"))
    assert "WORLD screenwriting" in studio.prompts[0]
