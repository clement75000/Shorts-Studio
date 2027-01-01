"""Fake versions of the outside tools, for tests and the demo.

They are quick, free and never use the internet.
"""

import math
import struct
import wave
import zlib
from array import array
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from shorts_studio.modules import (
    Actor,
    BadDesign,
    Modules,
    MusicError,
    Part,
    Shot,
    Speech,
    Take,
    Word,
)
from shorts_studio.pages import PageError

SECONDS_PER_WORD = 0.4
SAMPLES_PER_SECOND = 24_000


class FakeClaude:
    """Gives prepared answers, in order. An answer that is an error is raised."""

    def __init__(self, answers: Sequence[Any] = ()):
        self.answers = list(answers)
        self.prompts: list[str] = []

    def ask(self, prompt: str, schema: dict[str, Any], tools: Sequence[str] = ()) -> Any:
        self.prompts.append(prompt)
        if not self.answers:
            raise RuntimeError("The fake Claude has no answer left")
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class FakeVoice:
    """Writes silence, with made-up word timings."""

    service, voice, is_draft = "fake", "silence", True
    monthly_limit = None

    def billed(self, text: str, speed: int = 0) -> int:
        return len(text)

    def speak(self, text: str, audio: Path, speed: int = 0) -> Speech:
        each = SECONDS_PER_WORD / (1 + speed / 100)
        words = tuple(
            Word(word, round(i * each, 3), round((i + 1) * each, 3))
            for i, word in enumerate(text.split())
        )
        seconds = words[-1].end if words else 0.0
        audio.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(audio), "wb") as file:
            file.setnchannels(1)
            file.setsampwidth(2)
            file.setframerate(SAMPLES_PER_SECOND)
            file.writeframes(bytes(2 * round(seconds * SAMPLES_PER_SECOND)))
        return Speech(audio, words, seconds, self.service, self.voice, self.is_draft)


class FakeActors:
    """Four pretend voices, each with its own tone. A word lasts as long as for FakeVoice."""

    service, is_draft = "fake", False

    def __init__(self) -> None:
        self.asked: list[Part] = []

    def actors(self, language: str) -> list[Actor]:
        people = (("Ann", "female"), ("Bea", "female"), ("Carl", "male"), ("Dan", "male"))
        return [Actor(name, gender, f"{language}, pretend") for name, gender in people]

    def speak_all(self, parts: Sequence[Part], language: str, folder: Path) -> list[Take]:
        self.asked += parts
        files = []
        for number, part in enumerate(parts, 1):
            files.append(Take(folder / f"part-{number:02}.audio"))
            tone = 220 + 110 * [actor.name for actor in self.actors(language)].index(part.actor)
            _tone(files[-1].audio, len(part.text.split()) * SECONDS_PER_WORD, tone)
        return files

    def credits(self) -> float | None:
        return 1000


class FakeCompany(FakeVoice):
    """Like the real voice when the owner chose a service with many voices."""

    def __init__(self) -> None:
        self.people = FakeActors()

    def companies(self) -> list[FakeActors]:
        return [self.people]


def _tone(audio: Path, seconds: float, tone: int) -> None:
    """A quiet sound, with silence around it, as real voices have."""
    loud = array(
        "h",
        (
            round(6000 * math.sin(2 * math.pi * tone * i / SAMPLES_PER_SECOND))
            for i in range(round(seconds * SAMPLES_PER_SECOND))
        ),
    )
    silence = bytes(2 * SAMPLES_PER_SECOND // 5)
    with wave.open(str(audio), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(SAMPLES_PER_SECOND)
        file.writeframes(silence + loud.tobytes() + silence)


class FakeEngine3D:
    """Makes plain colored frames, one color per shot."""

    def __init__(self) -> None:
        self.rendered = 0

    def render(self, shot: Shot, folder: Path, percent: int = 100) -> list[Path]:
        folder.mkdir(parents=True, exist_ok=True)
        color = struct.pack(">I", zlib.crc32(shot.name.encode()))[:3]
        picture = _plain_png(max(1, 108 * percent // 100), max(1, 192 * percent // 100), color)
        frames = [folder / f"frame_{number:04}.png" for number in range(1, shot.frames + 1)]
        for frame in frames:
            if not frame.exists():
                frame.write_bytes(picture)
                self.rendered += 1
        return frames


class FakeYouTube:
    """Remembers uploads in memory."""

    def __init__(self) -> None:
        self.videos: dict[str, dict[str, Any]] = {}

    def upload(self, video: Path, title: str, description: str) -> str:
        youtube_id = f"fake-{len(self.videos) + 1}"
        self.videos[youtube_id] = {
            "title": title,
            "description": description,
            "bytes": video.stat().st_size,
            "public_at": None,
        }
        return youtube_id

    def find(self, code: str) -> str | None:
        return next((i for i, v in self.videos.items() if code in v["description"]), None)

    def schedule(self, youtube_id: str, when: datetime) -> None:
        self.videos[youtube_id]["public_at"] = when

    def results(self, youtube_id: str) -> dict[str, Any]:
        return {"views": 0} if youtube_id in self.videos else {}


class FakePages:
    """Gives prepared pages. Any other address cannot be opened."""

    def __init__(self) -> None:
        self.texts: dict[str, str] = {}
        self.pictures: dict[str, bytes] = {}

    def read(self, url: str) -> str:
        if url not in self.texts:
            raise PageError("this pretend page does not exist")
        return self.texts[url]

    def picture(self, url: str) -> bytes:
        if url not in self.pictures:
            raise PageError("this pretend page has no picture")
        return self.pictures[url]


class FakeTextEngine:
    """Makes empty pictures. A design that holds "BAD: reason" is refused for this reason."""

    def __init__(self) -> None:
        self.mistakes: list[list[str]] = []  # the answers of the next checks
        self.drawn: list[Path | None] = []  # the design of each full render

    def check(self, design: Path | None, texts: Mapping[str, Any], folder: Path) -> list[str]:
        self._read(design)
        return self.mistakes.pop(0) if self.mistakes else []

    def stills(
        self,
        design: Path | None,
        texts: Mapping[str, Any],
        folder: Path,
        frames: Sequence[int],
        percent: int,
    ) -> list[Path]:
        self._read(design)
        return [self._picture(folder / "stills", number, percent) for number in frames]

    def render(
        self, design: Path | None, texts: Mapping[str, Any], folder: Path, percent: int = 100
    ) -> Path:
        self._read(design)
        self.drawn.append(design)
        for number in range(1, texts["frames"] + 1):
            self._picture(folder / "texts", number, percent)
        return folder / "texts"

    @staticmethod
    def _read(design: Path | None) -> None:
        code = design.read_text(encoding="utf-8") if design else ""
        if "BAD: " in code:
            raise BadDesign(code.split("BAD: ")[1].splitlines()[0])

    @staticmethod
    def _picture(folder: Path, number: int, percent: int) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        picture = folder / f"text_{number:04}.png"
        picture.write_bytes(_plain_png(108 * percent // 100, 192 * percent // 100, bytes(4)))
        return picture


class FakeMusician:
    """A quiet tone instead of music. Another seed gives another tone."""

    def __init__(self, name: str = "ace-step"):
        self.name, self.takes_energies = name, name == "skill"
        self.problem: str | None = None  # raised by `make`
        self.why_missing: str | None = None
        self.orders: list[tuple[dict[str, Any], dict[str, Any], int]] = []

    def missing(self) -> str | None:
        return self.why_missing

    def make(
        self, order: Mapping[str, Any], spec: Mapping[str, Any], seed: int, folder: Path
    ) -> Path:
        if self.problem:
            raise MusicError(self.problem)
        self.orders.append((dict(order), dict(spec), seed))
        _tone(folder / "made.wav", spec["duration"], 200 + seed % 100 * 50)
        return folder / "made.wav"

    def stop(self) -> None:
        """It has nothing to stop."""


def fake_modules(answers: Sequence[Any] = ()) -> Modules:
    return Modules(
        FakeClaude(answers),
        FakeVoice(),
        FakeEngine3D(),
        FakeYouTube(),
        FakePages(),
        FakeTextEngine(),
        (FakeMusician(), FakeMusician("skill")),
    )


def _plain_png(width: int, height: int, color: bytes) -> bytes:
    """`color` has three bytes, or four with how much it hides."""

    def part(kind: bytes, data: bytes) -> bytes:
        length, check = len(data), zlib.crc32(kind + data)
        return struct.pack(">I", length) + kind + data + struct.pack(">I", check)

    header = struct.pack(">IIBBBBB", width, height, 8, 6 if len(color) == 4 else 2, 0, 0, 0)
    pixels = zlib.compress((b"\0" + color * width) * height)
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", header) + part(b"IDAT", pixels) + part(b"IEND", b"")
