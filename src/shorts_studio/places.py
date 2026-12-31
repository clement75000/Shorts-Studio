"""Where faces and things are on the screen, so that the texts can keep away from them.

Blender notes it for each picture that it makes (`note_places` in `blender/stage.py`). A
storyboard has one picture per shot, and its places count for the whole shot.
"""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from shorts_studio.modules import FRAMES_PER_SECOND

FILE = "places.jsonl"

type Box = list[int]


def tracks(
    shots: Sequence[Mapping[str, Any]],
    folders: Mapping[str, Path],
    speakers: Mapping[str, int],
    held: bool = False,
) -> dict[str, list[dict[str, Any]]]:
    """The shots, faces and things of `remotion/src/kit/texts.ts`.

    `folders` says where the pictures of each shot are, and `speakers` gives the number of each
    character who speaks. `held`: the pictures are stills, one per shot.
    """
    found: dict[str, list[dict[str, Any]]] = {"shots": [], "faces": [], "things": []}
    for shot in shots:
        first = round(shot["start"] * FRAMES_PER_SECOND)
        times = {"from": first, "to": first + shot["frames"]}
        found["shots"].append(times)
        noted = _read(folders[shot["name"]]) if shot["name"] in folders else {}
        if not noted:
            continue
        numbers = [max(noted)] if held else range(1, shot["frames"] + 1)
        for kind in ("faces", "things"):
            seen = [noted.get(number, {}).get(kind, {}) for number in numbers]
            for name in dict.fromkeys(name for places in seen for name in places):
                boxes = [places.get(name) for places in seen]
                if all(box == boxes[0] for box in boxes):
                    boxes = boxes[:1]
                found[kind].append(
                    {"id": name, "speaker": speakers.get(name, 0)} | times | {"boxes": boxes}
                )
    return found


def in_short(track: Mapping[str, Any]) -> dict[str, Any]:
    """For Claude: the area of the whole shot, in place of a box for each picture."""
    boxes = [box for box in track["boxes"] if box]
    if len(track["boxes"]) < 2 or not boxes:
        return dict(track)
    left, top, right, bottom = zip(*boxes, strict=True)
    area = [min(left), min(top), max(right), max(bottom)]
    return {**track, "boxes": f"{len(track['boxes'])} boxes, all inside {area}"}


def _read(folder: Path) -> dict[int, dict[str, dict[str, Box]]]:
    """The places of each picture. The last line counts: a picture may be made again."""
    try:
        lines = (folder / FILE).read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    noted = {}
    for line in lines:
        try:
            places = json.loads(line)
            noted[int(places["frame"])] = places
        except ValueError, KeyError, TypeError:
            continue  # cut off by a power failure
    return noted
