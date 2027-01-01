"""Installing and starting ACE-Step. Nothing is downloaded, and the model is never started."""

import hashlib
import io
import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from shorts_studio import music_model, music_tools
from shorts_studio.fakes import _tone
from shorts_studio.modules import MusicError
from shorts_studio.music_model import FOLDER, MARK, VERSION, AceStep, fetch
from shorts_studio.worker import only_worker

ORDER = {"description": "calm", "bpm": 80, "key": "D minor", "beats": 3, "style": "jazz"}


def _installed(data: Path) -> None:
    python = data / FOLDER / "python" / f"cpython-{music_model.PYTHON}-windows" / "python.exe"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"")
    (data / FOLDER / MARK).write_text(VERSION, encoding="utf-8")


def test_a_missing_model_says_how_to_install_it(tmp_path: Path) -> None:
    model = AceStep(tmp_path)
    assert "music install" in model.missing()
    with pytest.raises(MusicError, match="music install"):
        model.make(ORDER, {"duration": 20}, 1, tmp_path / "made")
    _installed(tmp_path)
    assert model.missing() is None
    (tmp_path / FOLDER / MARK).write_text("an older version", encoding="utf-8")
    assert model.missing()


@pytest.mark.parametrize(("video", "asked"), [(5, 10), (20.4, 22)])
def test_the_order_of_a_piece(tmp_path: Path, monkeypatch, video, asked) -> None:
    _installed(tmp_path)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    seen = {}

    def run(command, folder, environment, said, closing, minutes):
        seen.update(json.loads(Path(command[-1]).read_text("utf-8")), environment=environment)
        assert command[1] == "-I"
        said.write_text("", encoding="utf-8")
        _tone(Path(seen["out"]), 1, 300)
        return 0

    monkeypatch.setattr(music_model, "run_tied", run)
    music = AceStep(tmp_path).make(ORDER, {"duration": video}, 7, tmp_path / "made")
    assert music.is_file()
    assert (seen["seconds"], seen["seed"], seen["beats"]) == (asked, 7, 3)
    assert seen["environment"]["HF_HUB_OFFLINE"] == "1"
    assert "secret" not in seen["environment"].values()


def test_a_model_that_stops_is_explained(tmp_path: Path, monkeypatch) -> None:
    _installed(tmp_path)

    def run(command, folder, environment, said, *_rest):
        said.write_text("CUDA out of memory", encoding="utf-8")
        return 1

    monkeypatch.setattr(music_model, "run_tied", run)
    with pytest.raises(MusicError, match="out of memory"):
        AceStep(tmp_path).make(ORDER, {"duration": 20}, 7, tmp_path / "made")


class Answer(io.BytesIO):
    def __init__(self, data: bytes, status: int):
        super().__init__(data)
        self.status = status


@pytest.mark.parametrize("server_goes_on", [True, False])
def test_a_cut_download_goes_on(tmp_path: Path, monkeypatch, server_goes_on) -> None:
    whole = b"music" * 1000
    target, wanted = tmp_path / "a" / "model", hashlib.sha256(whole).hexdigest()
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "model.part").write_bytes(whole[:700])
    asked = []

    def answer(request, timeout):
        asked.append(request.get_header("Range"))
        return Answer(whole[700:], 206) if server_goes_on else Answer(whole, 200)

    monkeypatch.setattr(urllib.request, "urlopen", answer)
    fetch("https://example.org/model", target, wanted)
    fetch("https://example.org/model", target, wanted)  # it is there, so nothing is asked
    assert asked == ["bytes=700-"]
    assert target.read_bytes() == whole


def test_a_wrong_file_is_never_kept(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(urllib.request, "urlopen", lambda *_, **__: Answer(b"bad", 200))
    with pytest.raises(MusicError, match="not the file that it should be"):
        fetch("https://example.org/model", tmp_path / "model", "0" * 64)
    assert not [*tmp_path.iterdir()]


def test_no_internet_is_explained(tmp_path: Path, monkeypatch) -> None:
    def fail(*_args, **_options):
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(urllib.request, "urlopen", fail)
    with pytest.raises(MusicError, match="Try again"):
        fetch("https://example.org/model", tmp_path / "model", "0" * 64)


def test_a_full_disk_stops_before_any_download(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(music_model, "NEEDED", 10**18)
    with pytest.raises(MusicError, match="GB free"):
        music_model.install(tmp_path, lambda _: None)


def test_the_command_waits_for_the_app(tmp_path: Path, capsys) -> None:
    with only_worker(tmp_path):
        assert music_tools.use_music("check", tmp_path) == 1
    assert "Close the app first" in capsys.readouterr().out
    assert music_tools.use_music("check", tmp_path) == 1
    assert "music install" in capsys.readouterr().out
