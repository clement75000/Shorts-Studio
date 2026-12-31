"""The animated texts: their data, the pictures over a video, and the real Remotion.

The tests at the end start the real program. They are skipped where it is not installed; GitHub
installs it. It uses no account and, once installed, no internet.
"""

import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import imageio_ffmpeg
import pytest
from theatre import CONCEPT

from shorts_studio import cli, remotion_engine, series, texts_tools
from shorts_studio.fakes import FakeTextEngine, _plain_png
from shorts_studio.modules import BadDesign, Paused, TextsError
from shorts_studio.paths import REMOTION, SKILLS
from shorts_studio.remotion_engine import Remotion
from shorts_studio.video import make_video, measure, text_data

STANDARD = REMOTION / "src" / "Standard.tsx"
GREY = b"\x46\x5a\x6e"
WORDS = [
    {"text": "Two", "start": 0.1, "end": 0.5, "line": "line-1"},
    {"text": "feet", "start": 0.5, "end": 0.9, "line": "line-1"},
    {"text": "Run!", "start": 1.2, "end": 1.5, "line": "line-2"},
]
LINES = [
    {"id": "line-1", "start": 0.1, "end": 0.9, "speaker": "narrator"},
    {"id": "line-2", "start": 1.2, "end": 1.5, "speaker": "maid"},
]


def sample() -> dict:
    return text_data(WORDS, LINES, 2.0, "According to X", {"line-1": "Rome, 41"}, countdown=60)


# --- The data ---


def test_the_texts_get_picture_numbers() -> None:
    texts = sample()
    assert (texts["frames"], texts["fps"], texts["width"], texts["height"]) == (48, 24, 1080, 1920)
    first, second = texts["captions"]
    assert [word["text"] for word in first["words"]] == ["Two", "feet"]
    assert (first["from"], first["to"], first["speaker"]) == (2, 29, 0)
    assert (second["from"], second["to"], second["speaker"]) == (29, 44, 1)
    assert texts["note"] == "According to X"
    assert texts["extras"] == [{"from": 2, "to": 30, "text": "Rome, 41"}]
    assert texts["countdown"][0]["text"] == "1:00"
    assert texts["countdown"][-1] == {"from": 36, "to": 48, "text": "0:00"}
    for item in (*texts["captions"], *texts["countdown"], *texts["extras"]):
        assert 0 <= item["from"] < item["to"] <= 48


def test_a_video_may_have_no_texts() -> None:
    texts = text_data([], [], 1.0)
    assert texts["captions"] == texts["countdown"] == texts["extras"] == []


# --- The pictures over the video ---


def test_the_texts_lie_over_the_video_with_exact_colors(tmp_path: Path) -> None:
    frame, texts, video = tmp_path / "frame.png", tmp_path / "texts", tmp_path / "video.mp4"
    frame.write_bytes(_plain_png(108, 192, GREY))
    texts.mkdir()
    for number in range(1, 25):
        # Nothing in the first half, then a red that hides everything
        color = b"\xb0\x20\x18\xff" if number > 12 else bytes(4)
        (texts / f"text_{number:04}.png").write_bytes(_plain_png(108, 192, color))
    make_video([frame] * 24, None, texts, video)
    assert measure(video).seconds == pytest.approx(1, abs=0.05)
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-i", str(video)]
    command += ["-vf", "scale=in_color_matrix=bt709", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    shown = subprocess.run(command, capture_output=True, check=True).stdout  # noqa: S603
    size = 108 * 192 * 3
    assert list(shown[:3]) == pytest.approx(list(GREY), abs=4)
    assert list(shown[20 * size : 20 * size + 3]) == pytest.approx([0xB0, 0x20, 0x18], abs=4)


# --- The adapter, with a pretend Node.js ---

PRETEND = """
import json, pathlib, sys, time
_, command, file = sys.argv
job = json.loads(pathlib.Path(file).read_text(encoding="utf-8"))
code = pathlib.Path(job["design"]).read_text(encoding="utf-8") if job["design"] else ""
if "SLOW" in code:
    time.sleep(60)
if "STOP" in code:
    sys.exit(code)
out = pathlib.Path(job["out"])
out.mkdir(parents=True, exist_ok=True)
if command == "render":
    for frame in job.get("frames", range(job["texts"]["frames"])):
        (out / f"text_{frame + 1:04}.png").write_bytes(b"picture")
    if "LOST" in code:
        (out / "text_0003.png").unlink()
pathlib.Path(job["answer"]).write_text(json.dumps({"mistakes": ["too low"], "errors": []}))
"""


@pytest.fixture
def pretend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Remotion:
    script = tmp_path / "pretend.py"
    script.write_text(PRETEND, encoding="utf-8")
    monkeypatch.setattr(remotion_engine, "SCRIPT", script)
    monkeypatch.setattr(remotion_engine, "check_node", lambda: sys.executable)
    monkeypatch.setattr(remotion_engine, "is_installed", lambda: True)
    return Remotion(tmp_path / "data")


def design(folder: Path, code: str) -> Path:
    path = folder / "Design.tsx"
    path.write_text(code, encoding="utf-8")
    return path


def test_a_check_gives_the_mistakes(pretend: Remotion, tmp_path: Path) -> None:
    assert pretend.check(None, sample(), tmp_path / "try") == ["too low"]


def test_stills_are_counted_from_one(pretend: Remotion, tmp_path: Path) -> None:
    made = pretend.stills(None, sample(), tmp_path / "try", [20, 1], 40)
    assert [path.name for path in made] == ["text_0020.png", "text_0001.png"]
    assert all(path.is_file() for path in made)


def test_the_same_texts_are_drawn_once(pretend: Remotion, tmp_path: Path) -> None:
    one = pretend.render(None, sample(), tmp_path / "try", 40)
    (one / "text_0001.png").write_bytes(b"the first time")
    assert pretend.render(None, sample(), tmp_path / "again", 40) == one
    assert (one / "text_0001.png").read_bytes() == b"the first time"
    others = {
        pretend.render(None, sample(), tmp_path / "try", 100),
        pretend.render(None, sample() | {"note": "Y"}, tmp_path / "try", 40),
        pretend.render(design(tmp_path, "other"), sample(), tmp_path / "try", 40),
    }
    assert len(others | {one}) == 4


def test_missing_pictures_are_never_kept(pretend: Remotion, tmp_path: Path) -> None:
    with pytest.raises(TextsError, match="1 pictures"):
        pretend.render(design(tmp_path, "LOST"), sample(), tmp_path / "try")
    assert not [path for path in (tmp_path / "data" / "texts").iterdir() if path.suffix != ".new"]


@pytest.mark.parametrize(
    ("code", "error", "reason"),
    [
        ("TEXTS REFUSED: STOP one\ntwo", BadDesign, "STOP one\ntwo"),
        ("TEXTS STOPPED: STOP here", BadDesign, "It stops: STOP here"),
        ("STOP without a reason", TextsError, "The details are in"),
    ],
)
def test_a_design_that_fails_is_explained(pretend, tmp_path, code, error, reason) -> None:
    with pytest.raises(error, match=re.escape(reason)):
        pretend.check(design(tmp_path, code), sample(), tmp_path / "try")


def test_closing_the_app_stops_the_drawing(pretend: Remotion, tmp_path: Path) -> None:
    threading.Timer(0.5, pretend.stop).start()
    started = time.monotonic()
    with pytest.raises(Paused):
        pretend.render(design(tmp_path, "SLOW"), sample(), tmp_path / "try")
    assert time.monotonic() - started < 20


def test_no_key_reaches_the_program(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    assert "secret" not in remotion_engine._environment().values()


# --- The installation ---


def test_a_missing_installation_is_explained(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(remotion_engine, "PACKAGES", tmp_path)
    with pytest.raises(TextsError, match="texts install"):
        Remotion(tmp_path).check(None, sample(), tmp_path)


def test_a_new_version_is_installed_once(tmp_path: Path, monkeypatch) -> None:
    commands = []
    monkeypatch.setattr(remotion_engine, "PACKAGES", tmp_path)
    monkeypatch.setattr(remotion_engine, "_node", lambda: "node")
    monkeypatch.setattr(remotion_engine.shutil, "which", lambda name: name)
    monkeypatch.setattr(remotion_engine, "_install_with", commands.append)
    said = []
    assert remotion_engine.prepare(said.append)
    assert commands[0][:3] == ["npm", "ci", "--ignore-scripts"]
    assert commands[1][-1] == "install"
    assert said[-1] == "Remotion: ready"
    assert remotion_engine.prepare(said.append)
    assert len(commands) == 2


def test_the_app_opens_without_remotion(tmp_path: Path, monkeypatch) -> None:
    def fail(_command):
        raise TextsError("no internet")

    monkeypatch.setattr(remotion_engine, "PACKAGES", tmp_path)
    monkeypatch.setattr(remotion_engine, "_node", lambda: "node")
    monkeypatch.setattr(remotion_engine.shutil, "which", lambda name: name)
    monkeypatch.setattr(remotion_engine, "_install_with", fail)
    said = []
    assert not remotion_engine.prepare(said.append)
    assert "no internet" in said[-1]


def test_the_commands(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli, "use_texts", lambda action, _data: {"install": 0, "check": 1}[action])
    assert cli.main(["texts", "install"]) == 0
    assert cli.main(["texts", "check"]) == 1

    monkeypatch.setattr(remotion_engine, "Remotion", lambda _data: FakeTextEngine())
    assert texts_tools.use_texts("check", tmp_path) == 0
    assert "Remotion works" in capsys.readouterr().out
    assert measure(tmp_path / "texts-check" / "check.mp4").size == (432, 768)


# --- The project and the skills ---


def test_every_package_has_an_exact_version() -> None:
    project = json.loads((REMOTION / "package.json").read_text(encoding="utf-8"))
    versions = project["dependencies"] | project["devDependencies"] | project["overrides"]
    assert all(re.fullmatch(r"\d+\.\d+\.\d+", version) for version in versions.values())
    remotion = {v for n, v in versions.items() if n == "remotion" or n.startswith("@remotion/")}
    assert len(remotion) == 1


def test_the_copied_skills_say_where_they_come_from() -> None:
    copied = {path.name for path in SKILLS.glob("remotion-*")}
    about = (SKILLS / "README.md").read_text(encoding="utf-8")
    assert len(copied) == 6
    assert "82b4a2d87e24bab5384976b91a8aa2ed3da4162a" in about
    assert (SKILLS / "LICENSE-remotion-skills.txt").is_file()
    assert all((SKILLS / name / "SKILL.md").is_file() for name in copied)


# --- The real program ---

real = pytest.mark.skipif(not remotion_engine.is_installed(), reason="Remotion is not installed")


def changed(folder: Path, *changes: tuple[str, str]) -> Path:
    code = STANDARD.read_text(encoding="utf-8")
    for old, new in changes:
        assert old in code
        code = code.replace(old, new)
    return design(folder, code)


def full() -> dict:
    """Also a graphic in place of the extra text, and a face where the captions usually are."""
    items = [{"name": "ship", "figure": "20 m", "part": 0.5}]
    items.append({"name": "tower", "figure": "40 m", "part": 1})
    graphic = {"id": "graphic-1", "kind": "size", "from": 0, "to": 24, "items": items}
    graphic["text"] = "ship 20 m tower 40 m"
    face = {"id": "maid", "speaker": 1, "from": 24, "to": 48, "boxes": [[380, 1200, 620, 1400]]}
    shots = [{"from": 0, "to": 24}, {"from": 24, "to": 48}]
    return sample() | {"extras": [], "graphics": [graphic], "shots": shots, "faces": [face]}


@real
def test_the_apps_own_design_is_right(tmp_path: Path) -> None:
    # One start of the browser for all, because each takes long.
    engine = Remotion(tmp_path)
    hard = series.other_video(CONCEPT)
    after = hard["frames"]
    face = {"id": "maid", "speaker": 1, "from": after - 30, "to": after}
    hard["faces"] = [face | {"boxes": [[300, 1200, 700, 1400]]}]
    hard["shots"] = [{"from": 0, "to": after - 30}, {"from": after - 30, "to": after}]
    assert engine.check(None, hard, tmp_path / "try") == []
    [picture] = engine.stills(None, sample(), tmp_path / "try", [20], 40)
    start = picture.read_bytes()[:26]
    assert start[16:24] == (432).to_bytes(4) + (768).to_bytes(4)
    assert start[25] == 6  # transparent


@real
def test_mistakes_in_a_design_are_measured(tmp_path: Path) -> None:
    wrong = changed(
        tmp_path,
        ("fontSize: Math.min(82, ...sizes)", "fontSize: 40"),
        ("top,\n        height: LINES", "top: 1700,\n        height: LINES"),
        ("opacity: seen,", "opacity: 0.2,"),
        ("<Extra texts={texts} />", '<Extra texts={texts} /><b>{"Year " + 80}</b>'),
    )
    found = "\n".join(Remotion(tmp_path).check(wrong, sample(), tmp_path / "try"))
    assert '"Year 80" is not inside' in found
    assert "letters of 40 pixels" in found
    assert "is too low" in found
    assert 'the extra "Rome, 41" cannot be read' in found


@real
def test_a_covered_face_and_a_missing_graphic_are_mistakes(tmp_path: Path) -> None:
    wrong = changed(
        tmp_path,
        ("top,\n        height: LINES", "top: 1170,\n        height: LINES"),
        ("<Graphics texts={texts} />", ""),
        ("function Design({ texts }: { texts: Texts })", "function Design({ texts, look }: any)"),
        (
            "<Countdown texts={texts} />",
            "{look.showsAll ? <Countdown texts={texts} /> : null}",
        ),
    )
    series.settings_of(wrong).write_text('{"showsAll": 0}', encoding="utf-8")
    found = "\n".join(Remotion(tmp_path).check(wrong, full(), tmp_path / "try"))
    assert "covers the face of maid" in found
    assert 'the graphic "ship 20 m tower 40 m" cannot be read' in found
    assert "the countdown" in found  # the design read its settings


@real
def test_dangerous_code_never_runs(tmp_path: Path) -> None:
    top = 'const SPEAKERS = ["#ffffff"'
    wrong = changed(
        tmp_path,
        (
            top,
            'fetch("https://example.org");\nconst a = [].constructor;\nconst r = Math.random();\n'
            f"const n = window;\nconst d = Date.now();\n{top}",
        ),
        ("<AbsoluteFill>", '<AbsoluteFill><img src="x" />Hello'),
    )
    with pytest.raises(BadDesign) as refused:
        Remotion(tmp_path).check(wrong, sample(), tmp_path / "try")
    for reason in (
        '"fetch"',
        ".constructor",
        "Math.random",
        '"window"',
        '"Date"',
        "<img>",
        "Hello",
    ):
        assert reason in str(refused.value)
