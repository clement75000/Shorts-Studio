"""Makes music with ACE-Step 1.5, an AI model that runs on the owner's computer.

Everything of it is in `music-model/` of the owner's folder: its code, its weights and a Python of
its own, because it does not work with the app's. Each download has a fixed version and is checked.
Its code and weights have the MIT licence, and its authors allow commercial use of the music.
No other file starts it.
"""

import hashlib
import json
import logging
import os
import shutil
import subprocess
import threading
import urllib.request
import zipfile
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

from shorts_studio.claude_code import ALLOWED_VARIABLES
from shorts_studio.modules import MusicError
from shorts_studio.processes import run_tied

log = logging.getLogger(__name__)

FOLDER = "music-model"
MARK = "shorts-studio.txt"  # which version is complete
SCRIPT = Path(__file__).parent / "ace_step" / "generate.py"
INSTALL = r".\.venv\Scripts\shorts-studio.exe music install"
MINUTES = 15  # a piece of 35 seconds takes half a minute on a GTX 1660 Ti
INSTALL_MINUTES = 90
SHORTEST, LONGEST = 10, 600  # seconds that the model can make
NEEDED = 16_000_000_000  # bytes on the disk during the installation; 13 GB stay

CODE = "https://github.com/ace-step/ACE-Step-1.5.git"
COMMIT = "2e59c9d00d62c86ddb3d3b779203a20663f001f7"
PYTHON = "3.12.16"  # ACE-Step needs 3.11 or 3.12. This copy is never installed in Windows.
UV = "https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-pc-windows-msvc.zip"
UV_SUM = "4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f"
WEIGHTS = (
    "https://huggingface.co/ACE-Music/Ace-Step1.5/resolve/19671f406d603126926c1b7e2adc169acbcade22"
)
# Every file that the app uses, with its SHA-256. The language models are left out.
FILES = {
    "config.json": "74745ff704ea49164c3d2d1c99fc0670f3fc635a869f0aec2d1311e6a52d400a",
    "acestep-v15-turbo/config.json": (
        "74745ff704ea49164c3d2d1c99fc0670f3fc635a869f0aec2d1311e6a52d400a"
    ),
    "acestep-v15-turbo/silence_latent.pt": (
        "a778e9dd942f5e8b2c09c55370782d318834432b03dabbcdf70e6ed49ad6358b"
    ),
    "acestep-v15-turbo/model.safetensors": (
        "3f6e0797fad420a39bd33979eb6e840e30989e34a3794e843d23b60ec6e422d7"
    ),
    "Qwen3-Embedding-0.6B/added_tokens.json": (
        "c0284b582e14987fbd3d5a2cb2bd139084371ed9acbae488829a1c900833c680"
    ),
    "Qwen3-Embedding-0.6B/config.json": (
        "bb23c1607cfe059a58d8f0196cf1cebb52082b1056b8e358a579da80a5759420"
    ),
    "Qwen3-Embedding-0.6B/model.safetensors": (
        "0437e45c94563b09e13cb7a64478fc406947a93cb34a7e05870fc8dcd48e23fd"
    ),
    "Qwen3-Embedding-0.6B/special_tokens_map.json": (
        "76862e765266b85aa9459767e33cbaf13970f327a0e88d1c65846c2ddd3a1ecd"
    ),
    "Qwen3-Embedding-0.6B/tokenizer.json": (
        "def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a"
    ),
    "Qwen3-Embedding-0.6B/tokenizer_config.json": (
        "443bfa629eb16387a12edbf92a76f6a6f10b2af3b53d87ba1550adfcf45f7fa0"
    ),
    "Qwen3-Embedding-0.6B/vocab.json": (
        "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910"
    ),
    "vae/config.json": "14e019904df567f26df750317a70e2bd08f9f8f3c40ff4a24c97d1cd3f20ccd2",
    "vae/diffusion_pytorch_model.safetensors": (
        "da17edb604c40deaf09e9b24974e590d1ca83a374070e5d0884cfa4bed9a99b0"
    ),
}
# The code beside the weights is an older one. ACE-Step itself puts its own in place of it.
OWN_CODE = ("configuration_acestep_v15.py", "modeling_acestep_v15_turbo.py")
VERSION = hashlib.sha256(json.dumps([COMMIT, PYTHON, UV_SUM, WEIGHTS, FILES]).encode()).hexdigest()


class AceStep:
    """One of the two that can make music. See `Musician` in `modules.py`."""

    name = "ace-step"
    takes_energies = False  # it cannot follow the shots, so the app changes its volume

    def __init__(self, data: Path):
        self._home = data / FOLDER
        self._closing = threading.Event()

    def stop(self) -> None:
        """The app is closing: stops at once. The step makes this piece again later."""
        self._closing.set()

    def missing(self) -> str | None:
        if is_installed(self._home):
            return None
        return f"The AI model that makes the best music is not installed. Run: {INSTALL}"

    def make(
        self, order: Mapping[str, Any], spec: Mapping[str, Any], seed: int, folder: Path
    ) -> Path:
        if problem := self.missing():
            raise MusicError(problem)
        folder.mkdir(parents=True, exist_ok=True)
        music = folder / "piece.wav"
        music.unlink(missing_ok=True)
        # A little longer than the video: the app cuts it, and prefers a piece that ends in time.
        seconds = min(LONGEST, max(SHORTEST, round(spec["duration"] + 2)))
        wanted = {name: order[name] for name in ("description", "bpm", "key", "beats")}
        wanted |= {"seconds": seconds, "seed": seed, "out": str(music.resolve())}
        note, said = folder / "order.json", folder / "ace-step.txt"
        note.write_text(json.dumps(wanted, ensure_ascii=False), encoding="utf-8")
        code = run_tied(
            [_python(self._home), "-I", "-B", "-X", "utf8", SCRIPT, self._home / "app", note],
            folder,
            _environment(self._home) | {"HF_HUB_OFFLINE": "1"},
            said,
            self._closing,
            MINUTES,
        )
        if code or not music.is_file():
            text = said.read_text(encoding="utf-8", errors="replace").strip()
            raise MusicError(f"The AI model could not make the music: {text[-300:]}")
        return music


def is_installed(home: Path) -> bool:
    try:
        return (home / MARK).read_text(encoding="utf-8") == VERSION
    except OSError:
        return False


def install(data: Path, show: Callable[[str], None] = print) -> None:
    """Gets all of it. What is there already is checked and kept, so it can go on after a stop."""
    home = data / FOLDER
    home.mkdir(parents=True, exist_ok=True)
    there = sum(path.stat().st_size for path in _files(home))
    if shutil.disk_usage(home).free + there < NEEDED:
        raise MusicError(f"{home.drive or home} needs {NEEDED / 1e9:.0f} GB free for this")
    (home / MARK).unlink(missing_ok=True)
    show("1 of 3: the code of ACE-Step")
    _get_code(home / "app")
    show("2 of 3: its own Python and its packages, about 6 GB")
    _get_python(home)
    show("3 of 3: the model, about 6 GB")
    for name, wanted in FILES.items():
        show(f"  {name}")
        fetch(f"{WEIGHTS}/{name}", home / "app" / "checkpoints" / name, wanted)
    for name in OWN_CODE:
        code = home / "app" / "acestep" / "models" / "turbo" / name
        shutil.copy2(code, home / "app" / "checkpoints" / "acestep-v15-turbo" / name)
    shutil.rmtree(home / "cache", ignore_errors=True)  # only needed to install
    (home / MARK).write_text(VERSION, encoding="utf-8")
    show("ACE-Step: ready")


def _files(folder: Path) -> Iterator[Path]:
    for place, _, names in os.walk(folder):
        yield from (Path(place) / name for name in names)


def _get_code(app: Path) -> None:
    app.mkdir(exist_ok=True)
    if not (app / ".git").is_dir():
        _run(["git", "init", "--quiet"], app)
    if _run(["git", "rev-parse", "--verify", "--quiet", "HEAD"], app, check=False) != COMMIT:
        _run(["git", "fetch", "--quiet", "--depth", "1", CODE, COMMIT], app)
        _run(["git", "checkout", "--quiet", "--force", COMMIT], app)
    if changed := _run(["git", "status", "--porcelain", "--untracked-files=no"], app):
        raise MusicError(f"The code of ACE-Step was changed:\n{changed[:300]}\nDelete {app}")


def _get_python(home: Path) -> None:
    archive = home / "uv" / "uv.zip"
    fetch(UV, archive, UV_SUM)
    with zipfile.ZipFile(archive) as packed:
        packed.extract("uv.exe", archive.parent)
    command = [str(archive.parent / "uv.exe"), "sync", "--frozen", "--no-dev", "--python", PYTHON]
    _run(command, home / "app", _environment(home), show=True)
    _python(home)


def _python(home: Path) -> Path:
    found = [*(home / "python").glob(f"cpython-{PYTHON}-*/python.exe")]
    if len(found) != 1:
        raise MusicError(f"The Python of ACE-Step is missing. Run: {INSTALL}")
    return found[0]


def _environment(home: Path) -> dict[str, str]:
    """Nothing of it goes in Windows or in the owner's own folders."""
    kept = {name: value for name, value in os.environ.items() if name.upper() in ALLOWED_VARIABLES}
    return kept | {
        "UV_PYTHON_INSTALL_DIR": str(home / "python"),
        "UV_CACHE_DIR": str(home / "cache"),
        "UV_PYTHON_PREFERENCE": "only-managed",
        "UV_PYTHON_INSTALL_REGISTRY": "0",
        "UV_PYTHON_INSTALL_BIN": "0",
        "UV_LINK_MODE": "hardlink",
        "HF_HOME": str(home / "settings"),
        "HF_HUB_DISABLE_TELEMETRY": "1",
    }


def fetch(address: str, path: Path, wanted: str) -> None:
    """Downloads a file and checks it. A cut download goes on where it stopped."""
    if path.is_file() and _sum(path) == wanted:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f"{path.name}.part")
    have = new.stat().st_size if new.is_file() else 0
    request = urllib.request.Request(address)  # noqa: S310 - our own https addresses
    if have:
        request.add_header("Range", f"bytes={have}-")
    try:
        with urllib.request.urlopen(request, timeout=60) as answer:  # noqa: S310
            goes_on = answer.status == 206
            with new.open("ab" if goes_on else "wb") as file:
                shutil.copyfileobj(answer, file, 1 << 20)
    except OSError as error:
        if getattr(error, "code", None) != 416:  # everything was there already
            raise MusicError(f"{path.name} was not downloaded. Try again: {error}") from error
    if _sum(new) != wanted:
        new.unlink()
        raise MusicError(f"{path.name} is not the file that it should be, so it was deleted")
    new.replace(path)


def _sum(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _run(
    command: list[str],
    folder: Path,
    environment: Mapping[str, str] | None = None,
    check: bool = True,
    show: bool = False,
) -> str:
    """`show` lets a long command say itself how far it is."""
    program = shutil.which(command[0])
    if program is None:
        raise MusicError(f"{command[0]} is not installed")
    try:
        done = subprocess.run(  # noqa: S603 - fixed commands, without a shell
            [program, *command[1:]],
            cwd=folder,
            env=environment or os.environ | {"GIT_TERMINAL_PROMPT": "0"},
            stdin=subprocess.DEVNULL,
            stdout=None if show else subprocess.PIPE,
            stderr=None if show else subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
            timeout=INSTALL_MINUTES * 60,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise MusicError(f"The installation did not finish: {error}") from error
    if check and done.returncode:
        reason = (done.stderr or "").strip()[-300:]
        raise MusicError(f"The installation failed at {Path(command[0]).stem}. {reason}")
    return (done.stdout or "").strip()
