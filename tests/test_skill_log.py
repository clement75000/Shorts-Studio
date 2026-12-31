"""Which skills worked, and how the page shows it."""

import json
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient
from test_dashboard import LAST_60, SITE, make_app

from shorts_studio import art_direction, composer, motion, skill_log, storytelling, universe_tool
from shorts_studio.database import open_database
from shorts_studio.modules import PlanLimit
from shorts_studio.paths import SKILLS
from shorts_studio.skill_log import TASKS, at_work, planned, read
from shorts_studio.store import Store

CONCEPT = LAST_60["last_60_seconds"]


def test_the_names_are_those_of_real_skills() -> None:
    owner = {art_direction.SKILL.name, motion.SKILL.name, storytelling.SKILL.name}
    owner |= {universe_tool.SKILL.name, composer.SKILL.name}
    for task in TASKS.values():
        for skill in task.skills:
            assert skill in owner or (SKILLS / skill / "SKILL.md").is_file()


def test_a_task_is_shown_while_it_works(tmp_path: Path) -> None:
    job = SimpleNamespace(folder=tmp_path)
    with at_work(job, "ideas", CONCEPT) as delivery:
        assert read(tmp_path)[0]["state"] == "working"
        delivery.says("5  ideas")
    [entry] = read(tmp_path)
    assert (entry["state"], entry["delivered"]) == ("delivered", "5 ideas")


@pytest.mark.parametrize(
    ("error", "state"), [(ValueError("Bad"), "stopped"), (PlanLimit("Full"), "waiting")]
)
def test_a_problem_is_noted_and_goes_on(tmp_path: Path, error, state) -> None:
    with pytest.raises(type(error)), at_work(SimpleNamespace(folder=tmp_path), "ideas", CONCEPT):
        raise error
    assert read(tmp_path)[0]["state"] == state


@pytest.mark.parametrize("text", ["", "{", "3", '[{"task": "unknown"}]', "[3]"])
def test_a_bad_file_shows_nothing(tmp_path: Path, text: str) -> None:
    (tmp_path / skill_log.FILE).write_text(text, encoding="utf-8")
    assert read(tmp_path) == []


def test_only_the_steps_of_the_video_are_planned() -> None:
    assert [name for name, _ in planned(["script"], CONCEPT)] == ["script", "editor"]


def _start_video(store: Store) -> int:
    steps = ["idea", "script", "shot_list", "preview"]
    video = store.create_project(CONCEPT.id, "Hall", steps)
    store.start(video, "idea")
    return video


def test_the_page_shows_every_skill_of_the_workflow(tmp_path: Path) -> None:
    with closing(open_database(tmp_path / "studio.db")) as connection:
        video = _start_video(Store(connection))
    folder = tmp_path / f"videos/{video}/idea/1"
    folder.mkdir(parents=True)
    entry = {"task": "ideas", "state": "delivered", "delivered": "5 <ideas>", "opened": []}
    (folder / skill_log.FILE).write_text(json.dumps([entry]), encoding="utf-8")
    with TestClient(make_app(tmp_path), base_url=SITE) as browser:
        page = browser.get(f"/videos/{video}").text
    assert "5 &lt;ideas&gt;" in page
    assert "Judges the plan before any 3D work" in page
    skills = page.split('<section id="skills"')[1]
    assert skills.count("Planned") == 6
    assert "blender-character-rigging" in page
