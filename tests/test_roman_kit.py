"""Checks the Roman kit without Blender: its names, and its movements as numbers."""

import ast
import importlib.util
import itertools
import math

import pytest

from shorts_studio.concepts import load_concept
from shorts_studio.paths import CONCEPTS

CONCEPT = load_concept(CONCEPTS / "last_60_seconds")
FOLDER = CONCEPT.folder / "kit"
KIT = CONCEPT.kit


def load_moves():
    spec = importlib.util.spec_from_file_location("roman_moves", FOLDER / "moves.py")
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


@pytest.mark.parametrize("action", ["hide", "tremble", "look_around", "fall_to_knees"])
def test_fear_is_not_a_vibration(action):
    """The owner found fast shaking unnatural: nothing may change its way many times a second."""
    poses = [moves.pose("roman_man", action, frame / 48, 4, "") for frame in range(4 * 48)]
    for name in poses[0]:
        steps = [b.get(name, 0) - a.get(name, 0) for a, b in itertools.pairwise(poses)]
        turns = sum(a * b < 0 for a, b in itertools.pairwise(steps))
        assert turns <= 4 * 5, name


def test_hands_have_something_to_hold():
    """A hand that grabs, pulls or rests aims at a real place, not at the air."""
    held = moves.pose("roman_soldier", "grab", 2, 2)
    assert held["reach_r.curtain"] == held["on_curtain.held"] == 1
    assert moves.pose("roman_soldier", "pull", 0.9, 1, "", 0.5)["reach_l.their_wrist_r"] == 1
    knelt = moves.pose("roman_soldier", "kneel", 2, 2)
    assert knelt["reach_r.chest"] == knelt["reach_l.knee_l"] == 1
    hidden = moves.pose("roman_man", "hide", 1, 2)
    assert hidden["reach_r.chest"] == hidden["reach_l.hand_r"] == 1


def test_two_people_pull_and_follow_at_the_same_speed():
    for frame in range(27):
        moment = (0.95, frame / 24, 26 / 24)
        assert moves.travel(*moment, "pull") == moves.travel(*moment, "dragged_out")


def test_someone_who_knelt_stays_down_in_the_next_shot():
    state = moves.last_state(["hide", "dragged_out", "fall_to_knees"])
    assert moves.pose("roman_man", "tremble", 0.5, 2, state)["hips.dz"] == -moves.THIGH
    assert "hips.dz" not in moves.pose("roman_man", "tremble", 0.5, 2, "dragged_out")


def test_they_are_still_down_two_shots_later():
    assert moves.last_state(["fall_to_knees", "tremble", "look_around"]) == "fall_to_knees"
    assert moves.last_state(["fall_to_knees", "tremble", "stand"]) == "stand"


def test_an_open_curtain_does_not_open_again():
    first = moves.pose("curtain", "pulled_open", 0.0, 2, "sway")
    later = moves.pose("curtain", "pulled_open", 0.0, 2, "pulled_open")
    assert first["curtain.open"] == 0
    assert later["curtain.open"] == 1


def test_a_long_way_is_shortened_so_that_nobody_runs():
    walked, left = moves.travel(9.0, 0.0, 2.0)
    assert (walked, left) == (0.0, pytest.approx(2 * moves.FASTEST))
    walked, left = moves.travel(9.0, 2.0, 2.0)
    assert left == 0
