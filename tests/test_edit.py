"""The finished video, made with the real FFmpeg from plain pictures and a plain sound."""

import math
import struct
import subprocess
import wave
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import imageio_ffmpeg
import pytest
from library import CONCEPTS, NO_UNIVERSES
from starlette.testclient import TestClient

from shorts_studio.concepts import load_concept
from shorts_studio.dashboard.app import create_app
from shorts_studio.database import open_database
from shorts_studio.fakes import _plain_png, fake_modules
from shorts_studio.real_steps import real_functions
from shorts_studio.store import Store
from shorts_studio.video import Measured, find_problems, make_video, measure
from shorts_studio.worker import Worker

CONCEPT = load_concept(CONCEPTS / "last_60_seconds", NO_UNIVERSES)
RED = b"\xb0\x20\x18"
SECONDS, FRAMES = 2.0, 48


def sound(path: Path, volume: float) -> Path:
    with wave.open(str(path), "wb") as file:
        file.setparams((1, 2, 24000, 0, "NONE", ""))
        waves = (math.sin(n * 0.11) * volume * 32767 for n in range(int(24000 * SECONDS)))
        file.writeframes(b"".join(struct.pack("<h", int(w)) for w in waves))
    return path


class Studio:
    def __init__(self, connection, folder: Path):
        self.folder, self.store = folder, Store(connection)
        self.frames = folder / "frames"
        self.frames.mkdir()
        self.audio = sound(folder / "voice.wav", 0.05)
        functions = {"edit": real_functions({CONCEPT.id: CONCEPT})["edit"]}
        self.worker = Worker(self.store, functions, fake_modules(), folder)

    def pictures(self, width: int = 1080, height: int = 1920, color: bytes = RED) -> None:
        picture = _plain_png(width, height, color)
        for number in range(1, FRAMES + 1):
            (self.frames / f"frame_{number:04}.png").write_bytes(picture)

    def edit(self):
        steps = ["idea", "script", "voice", "shot_list", "render", "edit"]
        video = self.store.create_project(CONCEPT.id, "Curtain", steps)
        line = {"id": "line-1", "spoken": "Two feet", "on_screen": "Rome"}
        words = [{"text": "Two", "start": 0.1, "end": 0.5, "line": "line-1"}]
        voice = {"audio": str(self.audio), "seconds": SECONDS, "words": words}
        voice["lines"] = [{"id": "line-1", "start": 0, "end": 1}]
        shot = {"name": "shot-01", "folder": str(self.frames), "frames": FRAMES}
        for step, output in (
            ("idea", {"ideas": []}),
            ("script", {"lines": [line], "facts": {}, "source_note": "According to X"}),
            ("voice", voice),
            ("shot_list", {"seconds": SECONDS, "frames": FRAMES, "shots": []}),
            ("render", {"shots": [shot]}),
        ):
            attempt = self.store.start(video, step)
            self.store.finish(attempt, output)
            if step in ("idea", "script"):
                self.store.approve(video, step, attempt, choice=0 if step == "idea" else None)
        self.worker.run_next()
        return video, self.store.attempts(video, "edit")[-1]


@pytest.fixture
def studio(tmp_path: Path) -> Iterator[Studio]:
    with closing(open_database(tmp_path / "studio.db")) as connection:
        yield Studio(connection, tmp_path)


def test_the_finished_video_has_the_right_size_length_and_volume(studio: Studio) -> None:
    studio.pictures()
    _, done = studio.edit()
    assert done.error is None
    assert done.output["problems"] == []
    found = measure(Path(done.output["video"]))
    assert found.size == (1080, 1920)
    assert found.seconds == pytest.approx(SECONDS, abs=0.05)
    assert found.loudness == pytest.approx(-14, abs=1.5)  # the sound was much quieter


def test_missing_pictures_are_explained(studio: Studio) -> None:
    studio.pictures()
    (studio.frames / "frame_0007.png").unlink()
    _, done = studio.edit()
    assert done.error.startswith("1 of the full-size pictures are missing")
    assert "Full render" in done.error


def test_a_wrong_size_stops_the_step(studio: Studio) -> None:
    studio.pictures(108, 192)
    _, done = studio.edit()
    assert "The video is 108 x 192" in done.error


def test_black_pictures_and_silence_are_noticed(studio: Studio) -> None:
    studio.pictures(color=bytes(3))
    sound(studio.audio, 0)
    video = studio.folder / "dark.mp4"
    make_video(sorted(studio.frames.glob("*.png")), studio.audio, None, video)
    problems = find_problems(measure(video), has_voice=True)
    assert problems == [
        "The picture is black from 0.0 to 2.0 seconds",
        "The voice cannot be heard",
    ]


@pytest.mark.parametrize(
    ("loudness", "has_voice", "problems"),
    [
        (-14.5, True, []),
        (-22.0, True, ["The sound is too quiet"]),
        (-6.0, True, ["The sound is too loud"]),
        (None, True, ["The voice cannot be heard"]),
        (None, False, []),
    ],
)
def test_the_volume_is_judged(loudness, has_voice, problems) -> None:
    assert find_problems(Measured((1080, 1920), 30, loudness, []), has_voice) == problems


def test_colors_stay_the_same(studio: Studio) -> None:
    studio.pictures()
    video = studio.folder / "red.mp4"
    make_video(sorted(studio.frames.glob("*.png")), None, None, video)
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-i", str(video)]
    command += ["-vf", "scale=in_color_matrix=bt709", "-frames:v", "1"]
    command += ["-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    shown = subprocess.run(command, capture_output=True, check=True).stdout[:3]  # noqa: S603
    assert list(shown) == pytest.approx(list(RED), abs=4)


def test_the_owner_can_watch_and_download_it(studio: Studio) -> None:
    studio.pictures()
    video, _ = studio.edit()
    address = "127.0.0.1:8420"
    app = create_app(studio.folder / "studio.db", address, {CONCEPT.id: CONCEPT}, lambda: True)
    with TestClient(app, base_url=f"http://{address}") as browser:
        place = f"/videos/{video}/edit/1/video"
        assert browser.get(place).headers["content-type"] == "video/mp4"
        for wrong in ("edit/2", "edit/0", "render/1", "script/1"):
            assert browser.get(f"/videos/{video}/{wrong}/video").status_code == 404
