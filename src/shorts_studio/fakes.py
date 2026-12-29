"""Fake versions of the outside tools, for tests and the demo.

They are quick, free and never use the internet.
"""

import struct
import wave
import zlib
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from shorts_studio.modules import Modules, Shot, Speech, Word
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

    def read(self, url: str) -> str:
        if url not in self.texts:
            raise PageError("this pretend page does not exist")
        return self.texts[url]


def fake_modules(answers: Sequence[Any] = ()) -> Modules:
    return Modules(FakeClaude(answers), FakeVoice(), FakeEngine3D(), FakeYouTube(), FakePages())


def _plain_png(width: int, height: int, color: bytes) -> bytes:
    def part(kind: bytes, data: bytes) -> bytes:
        length, check = len(data), zlib.crc32(kind + data)
        return struct.pack(">I", length) + kind + data + struct.pack(">I", check)

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    pixels = zlib.compress((b"\0" + color * width) * height)
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", header) + part(b"IDAT", pixels) + part(b"IEND", b"")
