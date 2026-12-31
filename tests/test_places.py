"""Where the faces are, from the notes that Blender makes for each picture."""

import json
from pathlib import Path

from shorts_studio import places

SHOTS = [
    {"name": "shot-01", "start": 0.0, "frames": 3},
    {"name": "shot-02", "start": 0.125, "frames": 3},
]


def note(folder: Path, *lines: dict) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    text = "\n".join(json.dumps(line) for line in lines)
    (folder / places.FILE).write_text(text, encoding="utf-8")
    return folder


def at(frame: int, left: int) -> dict:
    return {"frame": frame, "faces": {"maid": [left, 0, left + 100, 100]}, "things": {}}


def test_each_picture_has_its_place(tmp_path: Path) -> None:
    folder = note(tmp_path / "one", at(1, 10), at(3, 5), at(3, 30))
    found = places.tracks(SHOTS, {"shot-02": folder}, {"maid": 1})
    assert found["shots"] == [{"from": 0, "to": 3}, {"from": 3, "to": 6}]
    [face] = found["faces"]
    assert (face["id"], face["speaker"], face["from"], face["to"]) == ("maid", 1, 3, 6)
    # Nothing was noted for the second picture, and the third was made again.
    assert face["boxes"] == [[10, 0, 110, 100], None, [30, 0, 130, 100]]
    assert "[10, 0, 130, 100]" in places.in_short(face)["boxes"]


def test_a_storyboard_holds_its_places(tmp_path: Path) -> None:
    found = places.tracks(SHOTS, {"shot-01": note(tmp_path / "one", at(2, 10))}, {}, held=True)
    [face] = found["faces"]
    assert (face["speaker"], face["boxes"]) == (0, [[10, 0, 110, 100]])


def test_unreadable_notes_change_nothing(tmp_path: Path) -> None:
    folder = note(tmp_path / "one", at(1, 10))
    with (folder / places.FILE).open("a", encoding="utf-8") as file:
        file.write('\n{"frame": 2, "fac')
    found = places.tracks(SHOTS, {"shot-01": folder, "shot-02": tmp_path / "none"}, {})
    assert found["faces"][0]["boxes"] == [[10, 0, 110, 100], None, None]
