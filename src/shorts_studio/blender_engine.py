"""The real 3D engine: Blender, on the owner's computer.

Each shot is rendered by its own Blender, one at a time. Pictures are kept in a folder named after
everything that can change them. So a retry or an interruption never renders the same picture
twice, and changing one shot does not touch the others.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Any

from shorts_studio import styles
from shorts_studio.modules import Paused, Shot
from shorts_studio.paths import ASSETS
from shorts_studio.processes import awake, tie_to_app

SCRIPTS = Path(__file__).parent / "blender"
VERSION = "5.2"
SHOT_MINUTES = 12 * 60  # a full shot may take a night on an old card
VRAM_LIMIT = 5 * 1024  # MiB


class EngineError(Exception):
    """Blender could not make the pictures. The message says why."""


def find_blender() -> Path:
    usual = Path(rf"C:\Program Files\Blender Foundation\Blender {VERSION}\blender.exe")
    if usual.is_file():
        return usual
    found = shutil.which("blender")
    if not found:
        raise EngineError(
            f"Blender {VERSION} was not found. Install it from"
            " https://www.blender.org/download/lts/ in its usual folder, then run this step again"
        )
    return Path(found)


class Blender:
    version, scripts = VERSION, SCRIPTS

    def __init__(self, data: Path, blender: Path | None = None, samples: int = 64):
        self._data = data
        self._blender = blender
        self._samples = samples
        self._closing = threading.Event()
        self.vram_peak: int | None = None  # MiB, over all shots since the app started

    def frames_folder(self, shot: Shot, percent: int) -> Path:
        """Where the pictures of this shot are kept: another scene has another folder."""
        kit = Path(shot.scene["kit"])
        made = hashlib.sha256()
        made.update(json.dumps(_what_matters(shot), sort_keys=True).encode())
        made.update(f"{percent} {self._samples_for(percent)}".encode())
        for path in sorted([*SCRIPTS.glob("*.py"), *kit.rglob("*")]):
            if path.is_file() and "__pycache__" not in path.parts:
                made.update(path.name.encode() + path.read_bytes())
        if code := shot.scene.get("code"):
            made.update(Path(code).read_bytes() if Path(code).is_file() else b"missing")
        if saved := shot.scene.get("saved_style"):
            made.update(styles.what_matters(Path(saved)))
        return self._data / "frames" / made.hexdigest()[:20]

    def stop(self) -> None:
        """The app is closing: stops at once. Every finished picture is kept."""
        self._closing.set()

    def is_ready(self, shot: Shot, percent: int) -> bool:
        """Whether every picture of this exact scene was made before."""
        frames = self.frames_folder(shot, percent)
        return all((frames / f"frame_{n:04}.png").is_file() for n in range(1, shot.frames + 1))

    def render(self, shot: Shot, folder: Path, percent: int = 100) -> list[Path]:
        # `folder` belongs to one attempt; the pictures are shared by all attempts.
        frames = self.frames_folder(shot, percent)
        wanted = [frames / f"frame_{number:04}.png" for number in range(1, shot.frames + 1)]
        for frame in wanted:
            if frame.is_file() and not is_whole(frame):
                frame.unlink()  # cut off by a power failure, so it is made again
        if all(frame.is_file() for frame in wanted):
            return wanted
        frames.mkdir(parents=True, exist_ok=True)
        folder.mkdir(parents=True, exist_ok=True)
        plan = folder / "plan.json"
        plan.write_text(json.dumps(shot.scene["plan"]), encoding="utf-8")
        log = folder / "blender.txt"
        command = [
            *(*self.try_command(shot, plan), "--shot", shot.name, "--out", str(frames)),
            *("--percent", str(percent), "--samples", str(self._samples_for(percent))),
        ]
        with log.open("w", encoding="utf-8", errors="replace") as output, awake():
            with self._watch_memory():
                code = self._run(command, output, shot.name)
        missing = [frame for frame in wanted if not frame.is_file()]
        if code or missing:
            raise EngineError(_explain(shot.name, log, len(missing)))
        return wanted

    def try_command(self, shot: Shot, plan: Path) -> list[str]:
        """Starts Blender on the scenes of a plan. `--shot` and `--out` must be added."""
        code, saved = shot.scene.get("code"), shot.scene.get("saved_style")
        return [
            *(str(self._blender or find_blender()), "--background", "--factory-startup"),
            *("--python-exit-code", "1", "--python", str(SCRIPTS / "stage.py"), "--"),
            *("--plan", str(plan.resolve()), "--kit", str(Path(shot.scene["kit"]).resolve())),
            *("--style", shot.scene["style"], "--assets", str(ASSETS)),
            *("--ready", str((self._data / "models").resolve())),
            *(("--code", str(Path(code).resolve())) if code else ()),
            *(("--saved-style", str(Path(saved).resolve())) if saved else ()),
        ]

    def part_command(self, kit: Path, style: str) -> list[str]:
        """Starts Blender on one kept 3D part. The part, its kind and the picture must be added."""
        return [
            *(str(self._blender or find_blender()), "--background", "--factory-startup"),
            *("--python-exit-code", "1", "--python", str(SCRIPTS / "part.py"), "--"),
            *("--kit", str(kit.resolve()), "--style", style),
            *("--ready", str((self._data / "models").resolve())),
        ]

    def show_part(self, part: Path, kind: str, kit: Path, style: str, picture: Path) -> None:
        """Builds a part alone and makes a picture of it. Raises EngineError if it fails."""
        command = [*self.part_command(kit, style), "--part", str(part.resolve())]
        command += ["--kind", kind, "--picture", str(picture.resolve())]
        log = picture.with_suffix(".txt")
        with log.open("w", encoding="utf-8", errors="replace") as output, self._watch_memory():
            code = self._run(command, output, part.stem)
        if code or not picture.is_file():
            raise EngineError(_explain(part.stem, log, 1))

    def check(self, shot: Shot, folder: Path) -> None:
        """Builds a shot without making pictures. Raises EngineError if its code does not run."""
        folder.mkdir(parents=True, exist_ok=True)
        plan, log = folder / "plan.json", folder / "blender.txt"
        plan.write_text(json.dumps(shot.scene["plan"]), encoding="utf-8")
        command = [*self.try_command(shot, plan), "--shot", shot.name, "--out", str(folder)]
        with log.open("w", encoding="utf-8", errors="replace") as output:
            code = self._run([*command, "--check"], output, shot.name)
        if code:
            raise EngineError(_explain(shot.name, log, shot.frames))

    def stills(
        self, shot: Shot, folder: Path, frames: list[int], percent: int, quick: bool = False
    ) -> list[Path]:
        """Makes a few pictures of a shot, to look at it before the whole preview.

        `quick` is for one picture only: it does not work out the movements of all the others.
        """
        made = folder / self.frames_folder(shot, percent).name  # other code, other pictures
        made.mkdir(parents=True, exist_ok=True)
        plan, log = made / "plan.json", made / "blender.txt"
        plan.write_text(json.dumps(shot.scene["plan"]), encoding="utf-8")
        command = [
            *(*self.try_command(shot, plan), "--shot", shot.name, "--out", str(made)),
            *("--percent", str(percent), "--samples", str(self._samples_for(percent))),
            *("--frames", *map(str, frames)),
            *(["--quick"] if quick else []),
        ]
        with log.open("w", encoding="utf-8", errors="replace") as output, self._watch_memory():
            code = self._run(command, output, shot.name)
        wanted = [made / f"frame_{number:04}.png" for number in frames]
        missing = [frame for frame in wanted if not frame.is_file()]
        if code or missing:
            raise EngineError(_explain(shot.name, log, len(missing)))
        return wanted

    def _run(self, command: list[str], output: IO[str], name: str) -> int:
        if self._closing.is_set():
            raise Paused("The app was closed")
        try:
            process = subprocess.Popen(  # noqa: S603 - our own command, without a shell
                command,
                stdout=output,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                creationflags=_apart(),
                env=_environment(),
            )
        except OSError as error:
            raise EngineError(f"Blender cannot start: {error}") from error
        tie = tie_to_app(process)
        end = time.monotonic() + SHOT_MINUTES * 60
        try:
            while process.poll() is None:
                if self._closing.wait(0.2):
                    raise Paused("The app was closed. The finished pictures are kept")
                if time.monotonic() > end:
                    raise EngineError(f"{name} took more than 12 hours")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            if tie:
                tie.close()
        return process.returncode

    def mistakes(self, shot: Shot, percent: int) -> list[str]:
        """What the automatic check found in a rendered shot, such as a hand that holds nothing."""
        found = self.frames_folder(shot, percent) / "mistakes.json"
        return json.loads(found.read_text(encoding="utf-8")) if found.is_file() else []

    def _samples_for(self, percent: int) -> int:
        return self._samples if percent > 50 else max(16, self._samples // 4)

    @contextmanager
    def _watch_memory(self) -> Iterator[None]:
        """Remembers the most memory used on the graphics card, if it can be read."""
        stop = threading.Event()

        def watch() -> None:
            while not stop.wait(1):
                used = vram_used()
                if used is None:
                    return
                self.vram_peak = max(used, self.vram_peak or 0)

        thread = threading.Thread(target=watch, daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join()


def is_whole(picture: Path) -> bool:
    """Whether a PNG has its last bytes."""
    with picture.open("rb") as file:
        size = file.seek(0, os.SEEK_END)
        file.seek(max(0, size - 12))
        return file.read() == b"\0\0\0\0IEND\xaeB`\x82"


def _what_matters(shot: Shot) -> Mapping[str, Any]:
    """What changes the pictures of a shot. The words and the sentences do not."""
    plan = shot.scene["plan"]
    names = [item["name"] for item in plan["shots"]]
    mine = plan["shots"][names.index(shot.name)]
    seen = {member["id"] for member in mine["cast"]}
    return {
        "style": shot.scene["style"],
        "view": {name: mine[name] for name in ("place", "light", "camera", "cast", "frames")}
        | {"set": mine.get("set", "")},
        "cast": [member for member in plan["cast"] if member["id"] in seen],
        # Movements carry on from the earlier shots.
        "before": [
            [member["id"], member["action"]]
            for item in plan["shots"][: names.index(shot.name)]
            for member in item["cast"]
            if member["id"] in seen
        ],
    }


def _explain(name: str, log: Path, missing: int) -> str:
    text = log.read_text(encoding="utf-8", errors="replace")
    found = re.findall(r"^SHOT STOPPED: (.+)$", text, re.MULTILINE)
    reason = found[-1] if found else f"{missing} pictures are missing"
    if re.search(r"out of (gpu |video )?memory", text, re.IGNORECASE):
        reason = "the graphics card has no memory left. Close other programs and try again"
    return f"{name}: {reason}. The details are in {log}"


def vram_used() -> int | None:
    command = shutil.which("nvidia-smi")
    if not command:
        return None
    query = [command, "--id=0", "--query-gpu=memory.used", "--format=csv,noheader,nounits"]
    try:
        answer = subprocess.run(  # noqa: S603 - fixed command
            query, capture_output=True, text=True, timeout=10, creationflags=_hidden()
        )
    except OSError, subprocess.TimeoutExpired:
        return None
    value = answer.stdout.strip()
    return int(value) if answer.returncode == 0 and value.isdigit() else None


def _hidden() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _apart() -> int:
    """Ctrl+C must stop the app, not the picture that Blender is making."""
    return _hidden() | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)


def _environment() -> dict[str, str]:
    """Blender needs Windows' own settings, but not the app's Python or anyone's keys."""
    kept = (
        *("SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE"),
        *("APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "SYSTEMDRIVE", "NUMBER_OF_PROCESSORS"),
        *("DISPLAY", "XDG_RUNTIME_DIR", "LANG"),
    )
    return {name: os.environ[name] for name in kept if name in os.environ}
