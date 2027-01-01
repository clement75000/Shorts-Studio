"""Composes original music with the script of the owner's music skill. No other file starts it.

The script makes every sound by itself: nothing is sampled, downloaded or made by an AI model. It
is the backup of `music_model.py`. The skill wants a sample that its user approved before a whole
piece. In this app the owner decided that Claude chooses the music, so the app approves a very
short sample by itself, and the owner changes the music afterwards.
"""

import json
import os
import shutil
import sys
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import imageio_ffmpeg

from shorts_studio.claude_code import ALLOWED_VARIABLES
from shorts_studio.modules import MusicError
from shorts_studio.processes import run_tied
from shorts_studio.skills import Skill

SKILL = Skill("media", "music")
SCRIPT = "scripts/score.py"
STYLES = {
    "piano-strings": "grand piano, a string section that swells, a cello line. Moving and calm",
    "pastoral": "harp, a flute melody over strings, a horn. Light and open",
    "soaring": "flowing cellos, high strings, horns, timpani swells. Large and full of hope",
    "epic": "string patterns, big drums, brass and choir. A trailer",
    "tension": "a ticking clock, short strings, drones, a strange piano. A thriller",
    "waltz": "piano, music box, sweeping strings, in three. A fairy tale",
    "fingerstyle": "one guitar, a cello, a soft shaker. Close and warm",
    "folk": "strummed guitar, stomps and claps, a whistle tune. Cheerful",
    "jazz": "walking bass, brushes, piano, vibraphone. Playful and relaxed",
    "celtic": "flute over harp and guitar, a hand drum. Dancing",
    "afro": "bells, hand drums and shakers, kalimba and marimba. Lively",
    "reggae": "organ on the offbeat, deep bass, echoes. Relaxed",
    "synthwave": "a pulsing bass, big drums, warm synthesizers. A drive at night",
    "chiptune": "the sound of old video games. Fast and funny",
    "lofi": "slow, soft drums, an old electric piano, dust. Cosy",
    "trap": "slow, deep bass, fast small drums, dark bells",
    "house": "a steady dance beat, an organ. Warm and moving",
    "techno": "a dark, mechanical dance beat",
    "dnb": "very fast drums, a deep bass, wide soft sounds",
    "rock": "loud guitars, a live drum kit, a singing solo",
    "funk": "a dancing bass, short guitar strokes, brass",
    "ambient": "slow, floating sounds and bells, no beat. Space and wonder",
}
OWN = "own"  # what the style has by itself
# The octave in which each instrument sings best.
LEADS = {
    **{"flute": 5, "violin": 5, "cello": 3, "horn": 4, "piano": 5, "epiano": 5, "harp": 5},
    **{"vibes": 5, "marimba": 4, "kalimba": 5, "musicbox": 6, "guitar": 4, "square": 5},
    **{"saw-lead": 4, "vocal-chop": 4},
}
TEXTURES = ("vinyl", "tape", "rain", "wind")
SAMPLE_SECONDS = 4
MINUTES = 15  # a piece takes about as long to make as to play


class Composer:
    """One of the two that can make music. See `Musician` in `modules.py`."""

    name = "skill"
    takes_energies = True  # it writes the music along the shots

    def __init__(self, data: Path):
        self._data = data
        self._closing = threading.Event()

    def stop(self) -> None:
        self._closing.set()

    def missing(self) -> str | None:
        return None  # the app gets its skills when it starts

    def make(
        self, order: Mapping[str, Any], spec: Mapping[str, Any], seed: int, folder: Path
    ) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        music = folder / "music.wav"
        music.unlink(missing_ok=True)
        style, wanted, full = order["style"], folder / "sample-spec.json", folder / "spec.json"
        wanted.write_text(json.dumps({"override": _change(order)}), encoding="utf-8")
        full.write_text(json.dumps(spec), encoding="utf-8")
        whole = str(folder.resolve())
        sample = ["sample", str(wanted.resolve()), "--out", whole, "--styles", style]
        self._run([*sample, "--seed", str(seed), "--seconds", str(SAMPLE_SECONDS)], folder)
        self._run(["approve", str(folder.resolve() / f"{style}-s{seed}")], folder)
        approved = str(folder.resolve() / "approved.json")
        self._run(["compose", str(full.resolve()), "--approved", approved, "--out", whole], folder)
        if not music.is_file():
            raise MusicError(f"The music is missing. The details are in {folder}")
        return music

    def _run(self, arguments: list[str], folder: Path) -> None:
        said = folder / f"{arguments[0]}.txt"
        command = [sys.executable, "-I", "-B", SKILL.path(SCRIPT), *arguments]
        if run_tied(command, folder, self._environment(), said, self._closing, MINUTES):
            text = said.read_text(encoding="utf-8", errors="replace").strip()
            raise MusicError(f"The music skill could not make the music: {text[-300:]}")

    def _environment(self) -> dict[str, str]:
        """The script looks for a program called ffmpeg, and the app has its own."""
        kept = {n: v for n, v in os.environ.items() if n.upper() in ALLOWED_VARIABLES}
        real = Path(imageio_ffmpeg.get_ffmpeg_exe())
        tool = self._data / "tools" / f"ffmpeg{real.suffix}"
        if not tool.is_file() or tool.stat().st_size != real.stat().st_size:
            tool.parent.mkdir(parents=True, exist_ok=True)
            new = tool.with_name(f"new-{tool.name}")
            shutil.copy2(real, new)
            new.replace(tool)
        path = next((name for name in kept if name.upper() == "PATH"), "PATH")
        others = kept.get(path, "")
        kept[path] = os.pathsep.join([str(tool.parent.resolve()), *([others] if others else [])])
        return kept


def _change(order: Mapping[str, Any]) -> dict[str, Any]:
    """What is different from the style. Only names that the app knows reach the script."""
    change: dict[str, Any] = {}
    if (lead := order["lead"]) in LEADS:
        change["lead"] = {"inst": lead, "oct": LEADS[lead], "min": 2, "rhythm": "lyrical"}
    if order["texture"] in TEXTURES:
        change["texture"] = order["texture"]
    return change
