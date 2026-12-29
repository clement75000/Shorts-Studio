"""The full render. The 3D engine is always a pretend one."""

import json
import subprocess
import sys
import textwrap
import threading
import time
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from shorts_studio import render
from shorts_studio.concepts import load_concept
from shorts_studio.dashboard.app import create_app
from shorts_studio.dashboard.run import worker_thread
from shorts_studio.database import open_database
from shorts_studio.fakes import _plain_png, fake_modules
from shorts_studio.modules import Modules, Paused
from shorts_studio.paths import CONCEPTS
from shorts_studio.real_steps import real_functions
from shorts_studio.render import describe_progress
from shorts_studio.store import Store
from shorts_studio.worker import Worker

CONCEPT = load_concept(CONCEPTS / "last_60_seconds")
PICTURE = _plain_png(1080, 1920, b"\x40\x20\x10")
SMALL = _plain_png(432, 768, b"\x40\x20\x10")
CAMERA = {"framing": "wide", "height": "eye", "move": "still", "target": "center"}
SHOT = {"start": 0, "seconds": 0.125, "frames": 3, "what": "A hall", "said": "", "cast": []}
SHOT |= {"place": "palace_hall", "light": "daylight", "camera": CAMERA}
PLAN = {
    "seconds": 0.25,
    "frames": 6,
    "cast": [],
    "missing": [],
    "shots": [SHOT | {"name": f"shot-{n:02}"} for n in (1, 2)],
}
VOICE = {"seconds": 0.25, "speed": 0, "voice": "Ava", "service": "azure", "lines": [], "words": []}


class Engine:
    """Keeps its pictures between attempts, as the real one does."""

    def __init__(self, folder: Path):
        self.folder, self.made, self.pause_at, self.ready = folder, 0, None, True
        self.vram_peak, self.picture = 3412, PICTURE

    def frames_folder(self, shot, percent: int) -> Path:
        return self.folder / f"{shot.name}-{percent}"

    def is_ready(self, shot, percent: int) -> bool:
        assert percent == 40
        return self.ready

    def mistakes(self, shot, percent: int) -> list[str]:
        return ["soldier: the right hand does not reach the curtain"] if "02" in shot.name else []

    def render(self, shot, folder: Path, percent: int = 100) -> list[Path]:
        place = self.frames_folder(shot, percent)
        place.mkdir(parents=True, exist_ok=True)
        frames = [place / f"frame_{n:04}.png" for n in range(1, shot.frames + 1)]
        for frame in frames:
            if not frame.is_file():
                if self.made == self.pause_at:
                    raise Paused("The app was closed")
                frame.write_bytes(self.picture)
                self.made += 1
        return frames


class Studio:
    def __init__(self, connection, folder: Path):
        self.folder, self.store, self.engine = folder, Store(connection), Engine(folder / "frames")
        self.modules = Modules(**(vars(fake_modules()) | {"engine": self.engine}))
        self.functions = {"render": real_functions({CONCEPT.id: CONCEPT})["render"]}
        self.worker = Worker(self.store, self.functions, self.modules, folder)

    def video(self, is_draft: bool = False) -> int:
        video = self.store.create_project(CONCEPT.id, "Curtain", ["voice", "shot_list", "render"])
        for step, output in (("voice", VOICE | {"is_draft": is_draft}), ("shot_list", PLAN)):
            self.store.finish(self.store.start(video, step), output)
        return video

    def last(self, video: int):
        return self.store.attempts(video, "render")[-1]


@pytest.fixture
def studio(tmp_path: Path) -> Iterator[Studio]:
    with closing(open_database(tmp_path / "studio.db")) as connection:
        yield Studio(connection, tmp_path)


def test_every_picture_is_made_at_full_size(studio: Studio) -> None:
    video = studio.video()
    studio.worker.run_next()
    done = studio.last(video)
    assert done.error is None
    assert done.output["frames"] == 6
    assert [shot["name"] for shot in done.output["shots"]] == ["shot-01", "shot-02"]
    assert done.output["mistakes"] == [
        "shot-02: soldier: the right hand does not reach the curtain"
    ]
    assert studio.store.step(video, "render").finished


def test_a_draft_voice_is_refused(studio: Studio) -> None:
    video = studio.video(is_draft=True)
    studio.worker.run_next()
    assert "draft voice" in studio.last(video).error
    assert studio.engine.made == 0


def test_the_video_must_look_like_the_approved_preview(studio: Studio) -> None:
    video = studio.video()
    studio.engine.ready = False
    studio.worker.run_next()
    assert "Run the Preview step again" in studio.last(video).error
    assert studio.engine.made == 0


def test_a_full_disk_is_explained_before_the_render(studio: Studio, monkeypatch) -> None:
    video = studio.video()
    monkeypatch.setattr(render.shutil, "disk_usage", lambda _: SimpleNamespace(free=2e9))
    studio.worker.run_next()
    assert "The disk has 2 GB free" in studio.last(video).error
    assert studio.engine.made == 0


def test_small_pictures_are_refused(studio: Studio) -> None:
    video = studio.video()
    studio.engine.picture = SMALL
    studio.worker.run_next()
    assert "is not 1080 x 1920 pixels" in studio.last(video).error


def test_an_interrupted_render_goes_on_by_itself(studio: Studio) -> None:
    video = studio.video()
    studio.engine.pause_at = 4
    studio.worker.run_next()
    assert studio.store.step(video, "render").state == "waiting"
    assert studio.last(video).error == "The app was closed"
    studio.engine.pause_at = None
    studio.worker.run_next()
    assert studio.store.step(video, "render").finished
    assert studio.engine.made == 6  # none was made twice


def test_a_crash_during_a_render_is_not_a_failure(studio: Studio) -> None:
    video = studio.video()
    studio.store.start(video, "render")
    studio.store.recover()
    assert studio.store.step(video, "render").state == "waiting"
    studio.worker.run_next()
    assert studio.store.step(video, "render").finished


def test_closing_the_app_does_not_wait_for_the_whole_render(studio: Studio) -> None:
    closing_now = threading.Event()
    studio.engine.stop = closing_now.set
    started = threading.Event()

    def endless(*_):
        started.set()
        assert closing_now.wait(20)
        raise Paused("The app was closed")

    studio.engine.render = endless
    video = studio.video()
    with worker_thread(studio.folder, studio.functions, studio.modules):
        assert started.wait(20)
    assert studio.store.step(video, "render").state == "waiting"


def test_progress_is_shown_in_plain_words(tmp_path: Path) -> None:
    assert describe_progress(tmp_path) == "Getting ready"
    one, two = tmp_path / "one", tmp_path / "two"
    for folder, count in ((one, 30), (two, 10)):
        folder.mkdir()
        for number in range(count):
            (folder / f"frame_{number:04}.png").touch()
    saved = {"shots": [[str(one), 30], [str(two), 70]], "already": 20, "started": 1000.0}
    (tmp_path / "progress.json").write_text(json.dumps(saved))
    # 20 new pictures in 2400 seconds, and 60 are left
    assert describe_progress(tmp_path, now=3400.0) == (
        "Shot 2 of 2: 40 of 100 pictures, about 2 hours left"
    )
    (tmp_path / "progress.json").write_text(json.dumps(saved | {"already": 35}))
    assert describe_progress(tmp_path, now=3400.0) == "Shot 2 of 2: 40 of 100 pictures"


def test_the_page_shows_the_progress_then_the_pictures(studio: Studio) -> None:
    video = studio.video()
    address = "127.0.0.1:8420"
    app = create_app(studio.folder / "studio.db", address, {CONCEPT.id: CONCEPT}, lambda: True)
    with TestClient(app, base_url=f"http://{address}") as browser:
        attempt = studio.store.start(video, "render")
        page = browser.get(f"/videos/{video}").text
        assert "Getting ready." in page
        assert "at the next start" in page
        studio.store.postpone(attempt, "The app was closed")
        studio.worker.run_next()
        page = browser.get(f"/videos/{video}").text
        assert "6 full-size pictures" in page
        assert f'src="/videos/{video}/render/2/1"' in page
        assert browser.get(f"/videos/{video}/render/2/1").content == PICTURE
        for wrong in ("1/1", "2/0", "2/3", "3/1", "0/1"):
            assert browser.get(f"/videos/{video}/render/{wrong}").status_code == 404


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows has job objects")
def test_a_program_never_outlives_the_app(tmp_path: Path) -> None:
    """As when the owner closes the terminal's window during a render."""
    sign = tmp_path / "alive.txt"
    child = f"import time\nwhile True:\n    open({str(sign)!r}, 'w').write(str(time.time()))\n"
    child += "    time.sleep(0.05)"
    app = textwrap.dedent(f"""
        import subprocess, sys, time
        from shorts_studio.processes import tie_to_app
        process = subprocess.Popen([sys.executable, "-c", {child!r}])
        tie = tie_to_app(process)
        assert tie
        print("ready", flush=True)
        time.sleep(60)
    """)
    command = [sys.executable, "-c", app]
    running = subprocess.Popen(command, stdout=subprocess.PIPE, text=True)  # noqa: S603
    assert running.stdout.readline().strip() == "ready"
    end = time.monotonic() + 20
    while not sign.is_file() and time.monotonic() < end:
        time.sleep(0.05)
    running.kill()
    running.wait()
    running.stdout.close()
    time.sleep(1)
    before = sign.read_text()
    time.sleep(1)
    assert sign.read_text() == before
