"""The 3D engine, the video and the preview step. Blender is always replaced by a small script."""

import json
import struct
import sys
import textwrap
import threading
import time
from contextlib import closing
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from shorts_studio import blender_engine
from shorts_studio.blender_engine import Blender, EngineError
from shorts_studio.concepts import load_concept
from shorts_studio.dashboard.app import create_app
from shorts_studio.database import open_database
from shorts_studio.fakes import FakeVoice, _plain_png, fake_modules
from shorts_studio.modules import Modules, Paused, Shot
from shorts_studio.paths import CONCEPTS
from shorts_studio.real_steps import real_functions
from shorts_studio.store import Store
from shorts_studio.video import VideoError, group_words, make_video, write_texts
from shorts_studio.worker import Worker

CONCEPT = load_concept(CONCEPTS / "last_60_seconds")


def member(name: str, action: str) -> dict:
    return {"id": name, "spot": "center", "action": action, "faces": "camera", "goes_to": ""}


def shot(number: int, frames: int, *cast: dict) -> dict:
    camera = {"framing": "wide", "height": "eye", "move": "still", "target": "center"}
    return {
        "name": f"shot-{number:02}",
        "start": 0.0,
        "seconds": frames / 24,
        "frames": frames,
        "what": "Something",
        "said": "words",
        "place": "palace_hall",
        "light": "daylight",
        "camera": camera,
        "cast": list(cast),
    }


def make_plan() -> dict:
    return {
        "seconds": 1.0,
        "frames": 24,
        "cast": [
            {"id": "claudius", "model": "roman_man", "who": "Claudius"},
            {"id": "soldier", "model": "roman_soldier", "who": "A soldier"},
        ],
        "shots": [
            shot(1, 10, member("claudius", "hide")),
            shot(2, 8, member("soldier", "walk")),
            shot(3, 6, member("claudius", "tremble")),
        ],
        "missing": [],
    }


def scene(plan: dict, number: int, kit: Path | None = None) -> Shot:
    item = plan["shots"][number]
    where = {"plan": plan, "kit": str(kit or CONCEPT.folder / "kit"), "style": "realistic"}
    return Shot(item["name"], item["seconds"], where)


KEPT = b"kept" + bytes(4) + b"IEND\xaeB`\x82"


# --- Blender, replaced by a script that writes plain pictures ---

PRETEND = """
import json, sys
from pathlib import Path
KEPT = b"kept" + bytes(4) + b"IEND\\xaeB`\\x82"
order = sys.argv[sys.argv.index("--") + 1:]
def get(name): return order[order.index(name) + 1]
plan = json.loads(Path(get("--plan")).read_text())
shot = next(s for s in plan["shots"] if s["name"] == get("--shot"))
out = Path(get("--out"))
made = out.parent.parent / "calls.txt"
made.open("a").write(shot["name"] + "\\n")
STOP
for number in range(1, shot["frames"] + 1):
    picture = out / f"frame_{number:04}.png"
    if not picture.exists():
        picture.write_bytes(Path(PICTURE).read_bytes())
"""


@pytest.fixture
def blender(tmp_path: Path, monkeypatch):
    """Makes an engine that starts Python instead of Blender."""
    monkeypatch.setattr(blender_engine, "vram_used", lambda: None)
    picture = tmp_path / "picture.png"
    picture.write_bytes(_plain_png(108, 192, b"\x40\x20\x10"))
    script = tmp_path / "pretend.py"
    real = blender_engine.subprocess.Popen

    def start(command, **options):
        if "--shot" in command:  # it is for Blender, not for FFmpeg
            command = [sys.executable, str(script), *command[command.index("--") :]]
        return real(command, **options)

    monkeypatch.setattr(blender_engine.subprocess, "Popen", start)

    def make(stop: str = "") -> Blender:
        text = PRETEND.replace("PICTURE", repr(str(picture))).replace("STOP", stop)
        script.write_text(textwrap.dedent(text), encoding="utf-8")
        return Blender(tmp_path / "data", blender=Path("blender"))

    make.calls = lambda: (tmp_path / "data" / "calls.txt").read_text().split()
    return make


def test_pictures_are_made_once_and_kept(blender, tmp_path):
    engine, plan = blender(), make_plan()
    first = engine.render(scene(plan, 0), tmp_path / "attempt-1", 40)
    again = engine.render(scene(plan, 0), tmp_path / "attempt-2", 40)
    assert len(first) == 10
    assert first == again
    assert blender.calls() == ["shot-01"]


def test_mistakes_found_in_a_shot_are_kept_with_its_pictures(blender, tmp_path):
    found = "soldier: the right hand does not reach the curtain"
    engine = blender(f"(out / 'mistakes.json').write_text(json.dumps([{found!r}]))")
    wanted = scene(make_plan(), 0)
    assert engine.mistakes(wanted, 40) == []
    engine.render(wanted, tmp_path / "a", 40)
    assert engine.mistakes(wanted, 40) == [found]


def test_an_interrupted_shot_goes_on(blender, tmp_path):
    plan = make_plan()
    broken = blender("Path(out / 'frame_0001.png').write_bytes(KEPT); sys.exit(3)")
    with pytest.raises(EngineError, match="shot-01: 9 pictures are missing"):
        broken.render(scene(plan, 0), tmp_path / "a", 40)
    frames = blender().render(scene(plan, 0), tmp_path / "b", 40)
    assert frames[0].read_bytes() == KEPT


def test_a_picture_cut_off_by_a_power_failure_is_made_again(blender, tmp_path):
    engine, plan = blender(), make_plan()
    first = engine.render(scene(plan, 0), tmp_path / "a", 40)
    whole = first[3].read_bytes()
    first[3].write_bytes(whole[:-5])
    first[4].write_bytes(b"")
    engine.render(scene(plan, 0), tmp_path / "b", 40)
    assert first[3].read_bytes() == first[4].read_bytes() == whole


def test_closing_the_app_stops_blender_at_once(blender, tmp_path):
    engine = blender("(out / 'frame_0001.png').write_bytes(KEPT); import time; time.sleep(60)")
    wanted = scene(make_plan(), 0)
    picture = engine.frames_folder(wanted, 100) / "frame_0001.png"

    def close():
        while not picture.is_file():
            time.sleep(0.02)
        engine.stop()

    threading.Thread(target=close, daemon=True).start()
    started = time.monotonic()
    with pytest.raises(Paused, match="finished pictures are kept"):
        engine.render(wanted, tmp_path / "a", 100)
    assert time.monotonic() - started < 30
    with pytest.raises(Paused):
        engine.render(wanted, tmp_path / "a", 100)


def test_a_shot_is_checked_with_claudes_code(blender, tmp_path):
    code = tmp_path / "scene.py"
    code.write_text("one")
    wanted = scene(make_plan(), 0)
    wanted.scene["code"] = str(code)
    blender("assert get('--code') and '--check' in order; sys.exit(0)").check(wanted, tmp_path)
    with pytest.raises(EngineError, match="line 3"):
        blender("print('SHOT STOPPED: line 3'); sys.exit(1)").check(wanted, tmp_path)


def test_a_few_pictures_can_be_made_to_look_at(blender, tmp_path):
    only = "assert order[order.index('--frames') + 1 :] == ['1', '5', '10']"
    wanted = scene(make_plan(), 0)
    made = blender(only).stills(wanted, tmp_path / "looks", [1, 5, 10], 40)
    assert [picture.name for picture in made] == [f"frame_{n:04}.png" for n in (1, 5, 10)]
    with pytest.raises(EngineError, match="line 3"):
        engine = blender("print('SHOT STOPPED: line 3'); sys.exit(1)")
        engine.stills(wanted, tmp_path / "looks", [1], 40)


def test_new_code_makes_new_pictures(tmp_path):
    engine, wanted = Blender(tmp_path), scene(make_plan(), 0)
    without = engine.frames_folder(wanted, 40)
    wanted.scene["code"] = str(tmp_path / "scene.py")
    names = {without, engine.frames_folder(wanted, 40)}  # the file is missing
    for text in ("one", "two"):
        (tmp_path / "scene.py").write_text(text)
        names.add(engine.frames_folder(wanted, 40))
    assert len(names) == 4


def test_the_reason_given_by_blender_is_shown(blender, tmp_path):
    engine = blender("print('SHOT STOPPED: model.zip is not in the assets folder'); sys.exit(1)")
    with pytest.raises(EngineError, match="model.zip is not in the assets folder"):
        engine.render(scene(make_plan(), 0), tmp_path / "a", 40)


def test_a_full_graphics_card_is_explained(blender, tmp_path):
    engine = blender("print('Error: Out of GPU memory'); sys.exit(1)")
    with pytest.raises(EngineError, match="Close other programs"):
        engine.render(scene(make_plan(), 0), tmp_path / "a", 40)


def folder(plan: dict, number: int, percent: int = 40, kit: Path | None = None) -> str:
    return Blender(Path("data")).frames_folder(scene(plan, number, kit), percent).name


def test_only_what_changes_the_pictures_makes_new_ones(tmp_path):
    plan, same = make_plan(), folder(make_plan(), 2)
    plan["shots"][2]["said"] = plan["shots"][2]["what"] = "Other words"
    plan["shots"][1]["cast"][0]["action"] = "notice"  # someone who is not in shot 3
    assert folder(plan, 2) == same

    plan["shots"][2]["camera"]["move"] = "push_in"
    assert folder(plan, 2) != same
    assert folder(make_plan(), 2, percent=100) != same

    kneels = make_plan()
    kneels["shots"][0]["cast"][0]["action"] = "fall_to_knees"  # he is still down in shot 3
    assert folder(kneels, 2) != same

    (tmp_path / "kit.py").write_text("changed")
    assert folder(make_plan(), 2, kit=tmp_path) != same


def test_blender_does_not_receive_private_settings(monkeypatch):
    monkeypatch.setenv("SOME_API_KEY", "secret")
    monkeypatch.setenv("PYTHONPATH", "elsewhere")
    given = blender_engine._environment()
    assert "PATH" in given
    assert not {"SOME_API_KEY", "PYTHONPATH"} & given.keys()


def test_a_missing_blender_is_explained(monkeypatch):
    monkeypatch.setattr(blender_engine.shutil, "which", lambda _: None)
    monkeypatch.setattr(Path, "is_file", lambda _: False)
    with pytest.raises(EngineError, match="blender.org"):
        blender_engine.find_blender()


# --- Texts ---


def words(*texts: str, line: str = "line-1", start: float = 0) -> list[dict]:
    times = [(start + i * 0.25, start + i * 0.25 + 0.2) for i in range(len(texts))]
    return [
        {"line": line, "text": t, "start": a, "end": b}
        for t, (a, b) in zip(texts, times, strict=True)
    ]


def test_captions_are_short_and_never_mix_sentences():
    said = words("He", "pulls.", "Claudius", "drops", "in", "fear,", "and", "more")
    said += words("Next", line="line-2", start=3)
    captions = [" ".join(w["text"] for w in caption) for caption in group_words(said)]
    assert captions == ["He pulls.", "Claudius drops in", "fear, and more", "Next"]


def test_texts_of_the_video(tmp_path):
    path = tmp_path / "texts.ass"
    said = words("Two", "{feet}")
    lines = [{"id": "line-1", "start": 0, "end": 0.45}]
    write_texts(path, said, lines, 10.5, "According to X", {"line-1": "Rome"}, countdown=60)
    text = path.read_text(encoding="utf-8")
    assert "(feet)" in text
    assert "According to X" in text
    assert "extra,,0,0,0,,Rome" in text
    shown = [line for line in text.splitlines() if ",countdown,,0" in line]
    assert len(shown) == 61
    assert shown[0].endswith(",,1:00")
    assert shown[0].startswith("Dialogue: 0,0:00:00.00")
    assert shown[-1].endswith(",,0:00")
    assert ",0:00:10.00,0:00:10.50," in shown[-1]


# --- The video ---


def boxes(video: Path) -> set[bytes]:
    data, at, found = video.read_bytes(), 0, set()
    while at < len(data):
        size, kind = struct.unpack(">I4s", data[at : at + 8])
        found.add(kind)
        at += size
    return found


def test_a_real_video_is_made(tmp_path):
    frame = tmp_path / "frame.png"
    frame.write_bytes(_plain_png(108, 192, b"\x40\x20\x10"))
    speech = FakeVoice().speak("Two feet", tmp_path / "voice.wav")
    texts = tmp_path / "texts.ass"
    write_texts(texts, words("Two", "feet"), [], 1.0, countdown=10)
    make_video([frame] * 24, speech.audio, texts, tmp_path / "video.mp4")
    assert {b"ftyp", b"moov", b"mdat"} <= boxes(tmp_path / "video.mp4")
    assert not list(tmp_path.glob("*.ffmpeg.txt"))


def test_a_video_that_fails_is_explained(tmp_path):
    frame = tmp_path / "frame.png"
    frame.write_bytes(b"not a picture")
    with pytest.raises(VideoError, match="could not be made"):
        make_video([frame], None, None, tmp_path / "video.mp4")


# --- The whole step, and the owner's answer ---


@pytest.fixture
def studio(tmp_path, blender):
    modules = fake_modules()
    real = Modules(**(vars(modules) | {"engine": blender()}))
    with closing(open_database(tmp_path / "studio.db")) as connection:
        store = Store(connection)
        worker = Worker(store, real_functions({CONCEPT.id: CONCEPT}), real, tmp_path)
        steps = ["idea", "script", "voice", "shot_list", "preview", "render"]
        video = store.create_project(CONCEPT.id, "Curtain", steps)
        speech = FakeVoice().speak("Two feet", tmp_path / "voice.wav")
        line = {"id": "line-1", "spoken": "Two feet", "on_screen": ""}
        idea = {"title": "C", "story": "S", "opening": "O", "end_point": "E", "caution": "C"}
        voice = {
            "audio": str(speech.audio),
            "seconds": speech.seconds,
            "words": words("Two", "feet"),
            "lines": [{"id": "line-1", "start": 0, "end": 0.45}],
        }
        for step, output in (
            ("idea", {"ideas": [idea]}),
            ("script", {"lines": [line], "facts": {}, "source_note": "According to X"}),
            ("voice", voice),
            ("shot_list", make_plan()),
        ):
            attempt = store.start(video, step)
            store.finish(attempt, output)
            if step in ("idea", "script"):
                store.approve(video, step, attempt, choice=0 if step == "idea" else None)
        yield store, worker, modules, video


def test_the_preview_needs_the_owners_approval(studio):
    store, worker, _, video = studio
    assert worker.run_next()
    attempt = store.attempts(video, "preview")[-1]
    assert attempt.error is None
    assert Path(attempt.output["video"]).is_file()
    assert attempt.output["frames"] == 24
    assert store.step(video, "preview").state == "needs_approval"


def test_a_refused_preview_makes_claude_plan_the_shots_again(studio, tmp_path):
    store, worker, modules, video = studio
    worker.run_next()
    address = "127.0.0.1:8420"
    app = create_app(tmp_path / "studio.db", address, {CONCEPT.id: CONCEPT}, lambda: True)
    with TestClient(app, base_url=f"http://{address}") as browser:
        page = browser.get(f"/videos/{video}").text
        assert f'src="/videos/{video}/preview/1/video"></video>' in page
        assert (
            browser.get(f"/videos/{video}/preview/1/video").headers["content-type"] == "video/mp4"
        )
        for wrong in ("0", "2", "-1"):
            assert browser.get(f"/videos/{video}/preview/{wrong}/video").status_code == 404
        token = page.split('name="form_token" value="')[1].split('"')[0]
        form = {
            "form_token": token,
            "attempt": store.attempts(video, "preview")[-1].id,
            "note": "Show the soldier sooner",
        }
        headers = {"Origin": f"http://{address}"}
        answer = browser.post(f"/videos/{video}/preview/refuse", data=form, headers=headers)
        assert answer.status_code == 200

    modules.claude.answers.append({"cast": [], "shots": [], "missing": []})
    worker.run_next()
    question = modules.claude.prompts[0]
    assert "Show the soldier sooner" in question
    assert "The last shot list" in question
    assert json.dumps(make_plan()["shots"])[:60] in question
