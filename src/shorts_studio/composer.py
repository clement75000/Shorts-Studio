"""Composes original music with the script of the owner's music skill. No other file starts it.

The script makes every sound by itself: nothing is sampled, downloaded or made by an AI model, so
the music needs no licence. Its rule is kept: no full piece before the owner listened to a sample
and chose it. Only the dashboard calls `approve`, when the owner clicks.
"""

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import imageio_ffmpeg

from shorts_studio.claude_code import ALLOWED_VARIABLES
from shorts_studio.modules import MusicError, Paused
from shorts_studio.processes import awake, tie_to_app
from shorts_studio.skills import Skill

SKILL = Skill("media", "music")
SCRIPT = "scripts/score.py"
# Natural instruments, which the skill offers unless the owner asks for electronic music.
STYLES = {
    "piano-strings": "grand piano, a string section that swells, a cello line. Moving and calm",
    "pastoral": "harp, a flute melody over strings, a horn. Light and open",
    "soaring": "flowing cellos, high strings, horns, timpani swells. Large and full of hope",
    "fingerstyle": "one guitar, a cello, a soft shaker. Close and warm",
    "folk": "strummed guitar, stomps and claps, a whistle tune. Cheerful",
    "celtic": "flute over harp and guitar, a hand drum. Dancing",
    "waltz": "piano, music box, sweeping strings, in three. A fairy tale",
    "jazz": "walking bass, brushes, piano, vibraphone. Playful and relaxed",
}
SAMPLE_SECONDS = 12
MINUTES = 15  # a piece takes about as long to make as to play


class Composer:
    def __init__(self, data: Path):
        self._data = data
        self._closing = threading.Event()

    def stop(self) -> None:
        self._closing.set()

    def samples(self, styles: Sequence[str], folder: Path) -> dict[str, Path]:
        """A short piece in each style, by style."""
        folder.mkdir(parents=True, exist_ok=True)
        order = ["sample", "--out", str(folder.resolve()), "--styles", ",".join(styles)]
        self._run([*order, "--seconds", str(SAMPLE_SECONDS)], folder / "samples.txt")
        made = {}
        for path in sorted(folder.glob("*/sample.json")):
            style = json.loads(path.read_text(encoding="utf-8"))["style"]
            if style in styles:
                made[style] = path.with_name("sample.wav")
        if missing := [style for style in styles if style not in made]:
            raise MusicError(f"These music samples are missing: {', '.join(missing)}")
        return made

    def approve(self, sample: Path) -> Path:
        """Writes down the sample that the owner chose. Call it only for the owner's own click."""
        self._run(["approve", str(sample.parent.resolve())], sample.with_name("approve.txt"))
        return sample.parent.with_name("approved.json")

    def compose(self, approved: Path, spec: Mapping[str, Any], folder: Path) -> Path:
        """The whole piece, in the style, key and tempo of the approved sample."""
        folder.mkdir(parents=True, exist_ok=True)
        order = folder / "spec.json"
        order.write_text(json.dumps(spec), encoding="utf-8")
        command = ["compose", str(order.resolve()), "--approved", str(approved.resolve())]
        self._run([*command, "--out", str(folder.resolve())], folder / "music.txt")
        music = folder / "music.wav"
        if not music.is_file():
            raise MusicError(f"The music is missing. The details are in {folder / 'music.txt'}")
        return music

    def _run(self, arguments: list[str], said: Path) -> None:
        if self._closing.is_set():
            raise Paused("The app was closed")
        script = SKILL.path(SCRIPT)
        with said.open("w", encoding="utf-8") as output, awake():
            process = subprocess.Popen(  # noqa: S603 - fixed commands, without a shell
                [sys.executable, "-I", "-B", str(script), *arguments],
                cwd=said.parent,
                env=self._environment(),
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
            )
            tie = tie_to_app(process)
            end = time.monotonic() + MINUTES * 60
            try:
                while process.poll() is None:
                    if self._closing.wait(0.1):
                        raise Paused("The app was closed. The music is made again later")
                    if time.monotonic() > end:
                        raise MusicError(f"The music took more than {MINUTES} minutes")
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                if tie:
                    tie.close()
        if process.returncode:
            text = said.read_text(encoding="utf-8", errors="replace").strip()
            raise MusicError(f"The music could not be made: {text[-300:]}")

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
