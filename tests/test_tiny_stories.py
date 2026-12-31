"""Checks Tiny Stories without Blender or Claude: its kit, and the steps of an invented story."""

import ast
import importlib.util
import itertools
import math
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from library import CONCEPTS, NO_UNIVERSES

from shorts_studio.concepts import load_concept
from shorts_studio.database import open_database
from shorts_studio.details import write_details
from shorts_studio.fakes import fake_modules
from shorts_studio.real_steps import real_functions
from shorts_studio.store import Store
from shorts_studio.stories import build_prompt, schema
from shorts_studio.worker import Job, Worker

# A narrator alone. The scripts where characters speak are in test_dialogue.py.
CONCEPT = replace(load_concept(CONCEPTS / "tiny_stories", NO_UNIVERSES), dialogue=False)
FOLDER = CONCEPT.folder / "kit"
KIT = CONCEPT.kit


def load_moves():
    spec = importlib.util.spec_from_file_location("tiny_moves", FOLDER / "moves.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


moves = load_moves()
EVERY_ACTION = [(model, action) for model, x in KIT.models.items() for action in x.actions]


def table(file: str, name: str) -> ast.Dict:
    """A dictionary written in a file that only Blender can run."""
    for node in ast.parse((FOLDER / file).read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == name:
            return node.value
    raise AssertionError(f"{file} has no {name}")


def keys(node: ast.Dict) -> set[str]:
    return {key.value for key in node.keys}


# --- The kit ---


def test_the_catalogue_promises_only_what_is_built() -> None:
    assert keys(table("stylized.py", "MODELS")) == set(KIT.models)
    assert {name: set(actions) for name, actions in moves.POSES.items()} == {
        name: set(model.actions) for name, model in KIT.models.items()
    }
    places = table("places.py", "PLACES")
    assert keys(places) == set(KIT.places) == {"garden"}
    [garden] = places.values
    assert keys(garden.args[1]) == set(KIT.lights)
    assert keys(table("places.py", "SPOTS")) == set(KIT.places["garden"].spots)


@pytest.mark.parametrize(("model", "action"), EVERY_ACTION)
@pytest.mark.parametrize("seconds", [1.0, 6.0])
def test_movements_are_smooth(model, action, seconds) -> None:
    """Between two frames, nothing may jump, and no size may disappear or turn over."""
    before = None
    for frame in range(round(seconds * 24)):
        t = frame / 24
        far, _ = moves.travel(3.0, t, seconds)
        now = moves.pose(model, action, t, seconds, "", far)
        assert all(math.isfinite(value) for value in now.values())
        for name, value in now.items():
            joint, what = name.split(".")
            if what in ("sx", "sy", "sz"):
                assert 0.05 < value < 1.3, (name, frame)
            if what == "small":
                assert -0.001 <= value <= moves.AWAY + 0.001, (name, frame)
            if before is None or joint.startswith("drop_"):  # a drop starts again at the top
                continue
            most = 0.13 if what in ("dx", "dy", "dz") else 26 if what in ("rx", "ry", "rz") else 0.3
            usual = 1 if what in ("sx", "sy", "sz") else 0
            assert abs(value - before.get(name, usual)) < most, (name, frame)
        before = now


def test_a_foot_on_the_floor_does_not_slide() -> None:
    on_floor = []
    for part in range(1, 50):
        distance = part / 100 * 2 * moves.STEP
        pose = moves.walk(distance, 0, 1)
        angle = math.radians(-pose["leg_l.rx"])
        on_floor.append(
            (
                distance + moves.LEG * math.sin(angle),
                pose["hips.dz"] + moves.LEG * (1 - math.cos(angle)),
            )
        )
    for where, high in on_floor:
        assert where == pytest.approx(on_floor[0][0], abs=0.001)
        assert high == pytest.approx(0, abs=0.001)


@pytest.mark.parametrize("action", list(KIT.models["sprout"].actions))
def test_nothing_vibrates(action) -> None:
    """The owner found fast shaking unnatural: nothing may change its way many times a second."""
    poses = [
        moves.pose("sprout", action, frame / 48, 4, "", frame / 48 * moves.FASTEST)
        for frame in range(192)
    ]
    for name in poses[0]:
        steps = [b.get(name, 0) - a.get(name, 0) for a, b in itertools.pairwise(poses)]
        turns = sum(a * b < -1e-12 for a, b in itertools.pairwise(steps))
        assert turns <= 4 * 5, name


def test_a_flower_that_opened_stays_open() -> None:
    assert moves.pose("flower", "bloom", 0, 2, "closed")["petal_0.rx"] < 10
    assert moves.pose("flower", "bloom", 0, 2, "bloom")["petal_0.rx"] == 80


# --- An invented story in the pipeline ---

IDEA = {"title": "A Lamp for Pip", "story": "S", "opening": "O", "end_point": "E", "caution": "C"}
INVENTED = "It is an invented story."


def line(spoken: str, facts=()) -> dict:
    return {"spoken": spoken, "on_screen": "", "facts": list(facts)} | {
        "not_a_fact_because": INVENTED
    }


SCRIPT = {
    "source_note": "",
    "lines": [
        line("Pip is afraid of the dark."),
        line("So he asks a star to stay."),
        line("The star says yes."),
        line("It snores."),
    ],
}
CLEAN = {"problems": []}
FINE = {"notes": []}


@pytest.fixture
def studio(tmp_path: Path) -> Iterator[tuple[Store, Worker, int]]:
    with closing(open_database(tmp_path / "studio.db")) as connection:
        store = Store(connection)
        worker = Worker(store, real_functions({CONCEPT.id: CONCEPT}), fake_modules(), tmp_path)
        video = store.create_project(CONCEPT.id, "x", ["idea", "script"], theme="x")
        attempt = store.start(video, "idea")
        store.finish(attempt, {"ideas": [IDEA]})
        store.approve(video, "idea", attempt, choice=0)
        yield store, worker, video


def test_no_fact_is_checked_so_none_is_stated() -> None:
    assert not CONCEPT.real_events
    assert CONCEPT.claude_builds  # the owner's decision
    assert load_concept(CONCEPTS / "last_60_seconds", NO_UNIVERSES).real_events


def test_an_invented_script_needs_no_facts(studio) -> None:
    store, worker, video = studio
    claude = worker._modules.claude
    claude.answers = [SCRIPT, CLEAN, FINE]
    assert worker.run_next()
    [done] = store.attempts(video, "script")
    assert done.error is None
    assert (done.output["facts"], done.output["source_note"]) == ({}, "")
    writing, review, editor = claude.prompts
    for prompt in claude.prompts:
        assert "FACTS\n" not in prompt
        assert "real events" not in prompt
        assert "{truth}" not in prompt
    assert "Never state anything about the real world as true" in writing
    assert "take it for a true statement about the real world" in review
    assert "there are no facts" in editor


def test_a_line_cannot_pretend_to_have_a_proof(studio) -> None:
    store, worker, video = studio
    claude = worker._modules.claude
    claude.answers = [SCRIPT | {"lines": [line("Pip knows it all.", [1])]}, SCRIPT, CLEAN, FINE]
    assert worker.run_next()
    assert "not in the list: [1]" in claude.prompts[1]
    assert store.attempts(video, "script")[-1].error is None


def job(tmp_path: Path, step: str, **results) -> Job:
    with closing(open_database(tmp_path / "studio.db")) as connection:
        store = Store(connection)
        project = store.project(store.create_project(CONCEPT.id, "x", ["idea"], theme="x"))
    folder = tmp_path / step
    folder.mkdir()
    return Job(
        project=project,
        step=step,
        input={},
        results=results,
        choices={"idea": 0},
        confirmed_by_owner={},
        history=[],
        other_titles=[],
        lessons=[],
        feedback=None,
        folder=folder,
        modules=fake_modules(),
    )


def test_ideas_are_invented_too(tmp_path: Path) -> None:
    prompt = build_prompt(job(tmp_path, "idea"), CONCEPT)
    assert "Every story is invented" in prompt
    assert "Never invent facts" not in prompt
    texts = schema(CONCEPT)["properties"]["ideas"]["items"]["properties"]
    assert "countdown" not in texts["end_point"]["description"]


def test_details_state_no_fact(tmp_path: Path) -> None:
    def text(words: str) -> dict:
        return {"text": words, "facts": [], "not_a_fact_because": INVENTED}

    script = SCRIPT | {"facts": {}}
    asked = job(
        tmp_path,
        "details",
        idea={"ideas": [IDEA]},
        script=script,
        voice={"seconds": 8.0},
        shot_list={"cast": [{"id": "pip", "model": "sprout", "who": "Pip"}]},
    )
    answer = {"title": text("A Lamp for Pip"), "description": [text("Pip wants a light.")]}
    asked.modules.claude.answers = [answer | {"hashtags": ["cartoon", "story"]}, CLEAN]
    made = write_details(asked, CONCEPT)
    assert "voice" in made["description"]  # every description says that it is synthetic
    assert not made["altered"]["answer"]
    writing, review = asked.modules.claude.prompts
    assert "Never present the story as true" in writing
    assert "FACTS\n" not in writing + review
