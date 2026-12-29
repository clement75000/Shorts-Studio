"""Checks the Roman kit without Blender: its names, and its movements as numbers."""

import ast
import importlib.util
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
