"""Checks the neutral kit without Blender: its names, its movements, and that it stays neutral."""

import ast
import importlib.util
import itertools
import math
import re

import pytest

from shorts_studio.concepts import load_concept
from shorts_studio.paths import CONCEPTS, KITS
from shorts_studio.shots import NEUTRAL, RULES

CONCEPT = load_concept(CONCEPTS / "last_60_seconds")
FOLDER = CONCEPT.kit.folder
KIT = CONCEPT.kit


def load_moves():
    spec = importlib.util.spec_from_file_location("neutral_moves", FOLDER / "moves.py")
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


# --- The catalogue promises only what the kit can build ---


def test_every_model_and_action_is_built():
    assert keys(table("stylized.py", "MODELS")) == set(KIT.models)
    assert {name: set(actions) for name, actions in moves.POSES.items()} == {
        name: set(model.actions) for name, model in KIT.models.items()
    }


def test_every_place_spot_and_light_is_built():
    places = table("places.py", "PLACES")
    assert keys(places) == set(KIT.places)
    for name, place in zip(places.keys, places.values, strict=True):
        _, lights, spots = place.args
        assert keys(lights) == set(KIT.lights)
        assert keys(spots) == set(KIT.places[name.value].spots)


# --- Movements ---


@pytest.mark.parametrize(("model", "action"), EVERY_ACTION)
@pytest.mark.parametrize("seconds", [1.0, 6.0])
def test_movements_are_smooth(model, action, seconds):
    """Between two frames, nothing may jump."""
    before = None
    for frame in range(round(seconds * 24)):
        t = frame / 24
        far, _ = moves.travel(3.0, t, seconds)
        now = moves.pose(model, action, t, seconds, "", far)
        assert all(math.isfinite(value) for value in now.values())
        for name, value in now.items():
            if before is None or name.startswith("spin."):  # a wheel may turn fast
                continue
            what = name.split(".")[1]  # meters, degrees, or a part from 0 to 1
            most = 0.12 if what in ("dx", "dy", "dz") else 26 if what in ("rx", "ry", "rz") else 0.3
            assert abs(value - before.get(name, 0)) < most, (name, frame)
        before = now


@pytest.mark.parametrize("step", [0.68, 0.44])
def test_a_foot_on_the_floor_does_not_slide(step):
    """While a foot lies flat, it moves back exactly as fast as the body moves forward."""
    half = moves.LEG / 2
    on_floor = []
    for part in range(10, 30):
        distance = part / 100 * 2 * step
        pose = moves.walk(distance, step)
        thigh = math.radians(-pose["thigh_l.rx"])
        shin = thigh - math.radians(pose["shin_l.rx"])
        ahead = half * (math.sin(thigh) + math.sin(shin))
        down = half * (math.cos(thigh) + math.cos(shin))
        hips = pose["hips.dz"] + moves.LEG + moves.ANKLE
        on_floor.append((distance + ahead, hips - down))
    for where, high in on_floor:
        assert where == pytest.approx(on_floor[0][0], abs=0.004)
        assert high == pytest.approx(moves.ANKLE, abs=0.004)


@pytest.mark.parametrize("action", ["speak", "work", "tremble", "look_around", "fall_to_knees"])
def test_fear_is_not_a_vibration(action):
    """The owner found fast shaking unnatural: nothing may change its way many times a second."""
    poses = [moves.pose("man", action, frame / 48, 4, "") for frame in range(4 * 48)]
    for name in poses[0]:
        steps = [b.get(name, 0) - a.get(name, 0) for a, b in itertools.pairwise(poses)]
        turns = sum(a * b < 0 for a, b in itertools.pairwise(steps))
        assert turns <= 4 * 5, name


def test_hands_have_something_to_hold():
    """A hand that rests aims at a real place, not at the air."""
    assert moves.pose("man", "kneel", 2, 2)["reach_l.knee_l"] == 1
    afraid = moves.pose("woman", "tremble", 1, 2)
    assert afraid["reach_r.chest"] == afraid["reach_l.hand_r"] == 1


def test_someone_who_knelt_stays_down_in_the_next_shot():
    state = moves.last_state(["walk", "fall_to_knees"])
    assert moves.pose("man", "speak", 0.5, 2, state)["hips.dz"] == -moves.THIGH
    assert "hips.dz" not in moves.pose("man", "speak", 0.5, 2, "walk")


def test_they_are_still_down_two_shots_later():
    assert moves.last_state(["fall_to_knees", "tremble", "look_around"]) == "fall_to_knees"
    assert moves.last_state(["fall_to_knees", "tremble", "stand"]) == "stand"


def test_a_long_way_is_shortened_so_that_nobody_runs():
    walked, left = moves.travel(9.0, 0.0, 2.0)
    assert (walked, left) == (0.0, pytest.approx(2 * moves.FASTEST))
    walked, left = moves.travel(9.0, 2.0, 2.0)
    assert left == 0


# --- It belongs to every story ---

# The Roman parts of the first video once came back in a story about London.
OF_ONE_STORY = re.compile(
    r"\b(rom(e|an|ans)|togas?|tunics?|sandals?|palaces?|emperors?|caesar|claudius|laurel|egypt\w*"
    r"|greek|greece|medieval|castles?|knights?|victorian|london|big ben|paris|bbc|soldiers?"
    r"|ancient|(1[0-8]|19)[0-9]{2}s?)\b",
    re.IGNORECASE,
)


def shared_texts():
    for folder in (KITS, CONCEPTS):
        for path in sorted(folder.rglob("*")):
            if path.suffix in (".toml", ".py", ".md") and path.name != "scoring.toml":
                text = path.read_text(encoding="utf-8")
                yield path.name, re.sub(r"\b(width = 1080|height = 1920)\b", "", text)
    yield "the rules of the shot list", RULES + NEUTRAL


def test_nothing_shared_belongs_to_one_story():
    """What all videos share may not name a time, a country or a story."""
    found = [
        f"{name}: {match[0]}"
        for name, text in shared_texts()
        for match in OF_ONE_STORY.finditer(text)
    ]
    assert found == []


def test_a_concept_without_a_kit_gets_the_neutral_one():
    assert KIT.neutral
    assert KIT.folder == KITS / "neutral"
    marbles = load_concept(FOLDER.parents[1] / "tests" / "concepts" / "marble_race").kit
    assert not marbles.neutral
