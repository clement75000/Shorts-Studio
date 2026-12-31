"""Moving everything to another folder: nothing may be lost, whatever stops it."""

import json
import os
import shutil
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path

import pytest

from shorts_studio import folders, moving
from shorts_studio.database import open_database
from shorts_studio.demo import FUNCTIONS, add_demo_video, demo_modules
from shorts_studio.folders import Choice, FolderError
from shorts_studio.paths import ROOT
from shorts_studio.store import Store
from shorts_studio.storyboard import note_pictures, pictures_of
from shorts_studio.worker import AlreadyRunning, Worker, only_worker


def fill(data: Path) -> Path:
    """A small studio. Returns the folder of its storyboard."""
    with closing(open_database(data / "studio.db")) as connection:
        store = Store(connection)
        video = store.create_project("rome", "Rome", ["storyboard"])
        place = data / "videos" / "1" / "storyboard" / "1"
        picture = data / "storyboards" / "1" / "a.png"
        for path in (place / "chat.jsonl", picture, data / "frames" / "x" / "frame_0001.png"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(f"{path}".encode())
        note_pictures(place, {"shot-01": picture})
        attempt = store.start(video, "storyboard")
        shown = str(picture).replace("\\", "/").upper()  # Windows does not care, so neither may we
        empty = data / "text-designs" / "check"
        empty.mkdir(parents=True)
        output = {
            "video": str(place / "a.mp4"),
            "empty": str(empty),
            "list": [{"p": shown}],
            "text": f"see {data}",
        }
        store.finish(attempt, output)
    read_only = data / "skills" / "object"
    read_only.parent.mkdir()
    read_only.write_bytes(b"git")
    read_only.chmod(0o444)
    return place


@pytest.fixture
def old(tmp_path: Path) -> Path:
    folder = tmp_path / "old"
    fill(folder)
    folders.save(Choice(str(folder)))
    return folder


@pytest.fixture
def new(old: Path, tmp_path: Path) -> Path:
    return folders.ask_for_move(str(tmp_path / "new"))


def contents(folder: Path) -> dict[str, bytes]:
    found = {str(path.relative_to(folder)): path for path in folder.rglob("*") if path.is_file()}
    return {name: path.read_bytes() for name, path in found.items() if "worker.lock" not in name}


def output_of(data: Path) -> dict:
    with closing(open_database(data / "studio.db")) as connection:
        return Store(connection).attempts(1, "storyboard")[0].output


def test_everything_moves(old: Path, new: Path) -> None:
    before = contents(old)
    assert moving.ready().data == new
    assert not old.exists()
    assert contents(new).keys() == before.keys()
    changed = {name for name, text in contents(new).items() if text != before[name]}
    assert changed <= {"studio.db", str(Path("videos/1/storyboard/1/pictures.json"))}
    assert folders.read() == Choice(str(new))
    output = output_of(new)
    assert output["video"] == str(new / "videos" / "1" / "storyboard" / "1" / "a.mp4")
    assert Path(output["list"][0]["p"]).is_file()
    assert Path(output["empty"]).is_dir()
    assert output["text"] == f"see {old}"  # only a path is corrected, not a sentence
    pictures = pictures_of(new / "videos" / "1" / "storyboard" / "1")
    assert pictures["shot-01"] == new / "storyboards" / "1" / "a.png"
    assert moving.ready().data == new  # and nothing more to do


def test_changes_that_sqlite_holds_in_a_second_file_move_too(old: Path, new: Path) -> None:
    with closing(open_database(old / "studio.db")) as connection:
        connection.execute("PRAGMA wal_autocheckpoint = 0")
        Store(connection).create_project("rome", "The newest", ["idea"])
        assert (old / "studio.db-wal").stat().st_size
        copy = new / "studio.db"
        copy.parent.mkdir()
        moving._copy_database(old / "studio.db", copy)
        with closing(open_database(copy)) as other:
            assert [p.title for p in Store(other).projects()] == ["Rome", "The newest"]
        listed = moving.Moved(str(old / "studio.db"), str(copy), 0, 0)
        assert not listed.is_unchanged()  # so it would not be deleted


@pytest.mark.parametrize("where", ["_copy_file", "correct_paths", "_note_moved"])
def test_a_move_that_is_cut_goes_on(old: Path, new: Path, monkeypatch, where: str) -> None:
    before, real, calls = contents(old), getattr(moving, where), []

    def cut(*arguments):
        calls.append(arguments)
        if len(calls) == 2 or where != "_copy_file":
            raise KeyboardInterrupt
        real(*arguments)

    with monkeypatch.context() as patch:
        patch.setattr(moving, where, cut)
        with pytest.raises(KeyboardInterrupt):
            moving.ready()
    assert contents(old) == before
    assert folders.read().folder == str(old)
    assert moving.ready().data == new
    assert not old.exists()
    assert Path(output_of(new)["list"][0]["p"]).is_file()


def test_a_deletion_that_is_cut_goes_on(old: Path, new: Path, monkeypatch) -> None:
    def cut(_folder):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(moving, "_tidy", cut)
        with pytest.raises(KeyboardInterrupt):
            moving.ready()
    assert folders.read() == Choice(str(new), delete=True)
    assert moving.ready().data == new
    assert not old.exists()


def test_a_wrong_copy_deletes_nothing(old: Path, new: Path, monkeypatch, capsys) -> None:
    before = contents(old)
    monkeypatch.setattr(shutil, "copy2", lambda _, copy: Path(copy).write_bytes(b"damaged"))
    assert moving.ready().data == old  # the owner can go on working
    assert "not the same" in capsys.readouterr().out
    assert contents(old) == before
    assert folders.read().move_to == str(new)


def test_a_path_that_would_be_lost_stops_the_move(old: Path, new: Path, monkeypatch) -> None:
    real = moving._copy_file
    forget = lambda one, two: None if one.name == "a.png" else real(one, two)  # noqa: E731
    monkeypatch.setattr(moving, "_copy_file", forget)
    assert moving.ready().data == old
    assert (old / "storyboards" / "1" / "a.png").is_file()


def test_new_and_changed_files_stay(old: Path, new: Path, monkeypatch, capsys) -> None:
    real = folders.save

    def meanwhile(choice: Choice) -> None:
        real(choice)
        if choice.delete:
            (old / "new.txt").write_bytes(b"new")
            (old / "storyboards" / "1" / "a.png").write_bytes(b"changed after the copy")

    monkeypatch.setattr(folders, "save", meanwhile)
    moving.ready()
    assert contents(old).keys() == {"new.txt", str(Path("storyboards/1/a.png"))}
    assert "was not deleted" in capsys.readouterr().out
    assert folders.read() == Choice(str(new))


def test_a_file_in_use_is_deleted_later(old: Path, new: Path, monkeypatch, capsys) -> None:
    busy, real = old / "storyboards" / "1" / "a.png", moving._remove

    def refuse(path: Path) -> None:
        if path == busy:
            raise PermissionError("in use")
        real(path)

    with monkeypatch.context() as patch:
        patch.setattr(moving, "_remove", refuse)
        assert moving.ready().data == new
    assert busy.is_file()
    assert "in use" in capsys.readouterr().out
    moving.ready()
    assert not old.exists()


def test_the_app_must_be_closed(old: Path, new: Path) -> None:
    before = contents(old)
    with only_worker(old), pytest.raises(AlreadyRunning):
        moving.ready()
    assert contents(old) == before
    assert not new.exists()


# --- Out of the project -----------------------------------------------------------------------


@pytest.fixture
def project() -> Path:
    """A project from before the owner could choose, where Git keeps one of two concepts."""
    place = folders.PROJECT
    fill(place / "data")
    for name in ("concepts/shared/a.toml", "concepts/mine/a.toml", "universes/mine/b.json"):
        (place / name).parent.mkdir(parents=True)
        (place / name).write_bytes(b"{}")
    return place


def test_the_first_start_empties_the_project(project: Path) -> None:
    git = shutil.which("git")
    for command in (["init", "-q"], ["add", "concepts/shared"]):
        subprocess.run([git, *command], cwd=project, check=True)  # noqa: S603
    found = moving.ready()
    assert found.data == folders.FIRST_CHOICE
    assert {path.name for path in found.concepts.iterdir()} == {"shared", "mine"}
    assert (found.universes / "mine" / "b.json").is_file()
    assert Path(output_of(found.data)["list"][0]["p"]).is_relative_to(found.data)
    left = {path for path in contents(project) if not path.startswith(".git")}
    assert left == {str(Path("concepts/shared/a.toml"))}  # Git removes this one itself


def test_without_git_no_concept_is_deleted(project: Path) -> None:
    found = moving.ready()
    assert (found.concepts / "mine").is_dir()
    assert (project / "concepts" / "mine" / "a.toml").is_file()
    assert not (project / "data").exists()


def test_the_first_folder_can_be_refused(project: Path) -> None:
    folders.FIRST_CHOICE.mkdir(parents=True)
    (folders.FIRST_CHOICE / "holiday.jpg").write_bytes(b"x")
    before = contents(project)
    with pytest.raises(FolderError, match="Choose another folder with"):
        moving.ready()
    assert contents(project) == before
    other = folders.FIRST_CHOICE.with_name("other")
    moving.choose(str(other))
    assert moving.ready().data == other


def test_what_an_unfinished_copy_already_holds_is_kept(project: Path) -> None:
    ready = folders.FIRST_CHOICE / "concepts" / "earlier" / "a.toml"
    ready.parent.mkdir(parents=True)
    ready.write_bytes(b"earlier")
    (folders.FIRST_CHOICE / folders.MARKER).write_bytes(b"")
    found = moving.ready()
    assert ready.read_bytes() == b"earlier"
    assert (found.concepts / "mine").is_dir()
    assert not (found.data / folders.MARKER).exists()


def test_a_new_computer_starts_empty() -> None:
    found = moving.ready()
    assert [path.name for path in found.data.iterdir()] == ["concepts"]


# --- A drive with another letter --------------------------------------------------------------


def test_a_studio_that_is_already_there_is_used(old: Path, tmp_path: Path) -> None:
    other = tmp_path / "other"
    os.rename(old, other)
    with pytest.raises(FolderError, match=r"no studio\.db"):
        moving.choose(str(tmp_path))
    moving.choose(str(other))
    assert moving.ready().data == other
    assert Path(output_of(other)["list"][0]["p"]).is_file()


# --- The project stays clean ------------------------------------------------------------------


def test_the_app_writes_nothing_in_the_project(tmp_path: Path) -> None:
    def files() -> set[Path]:
        places = [ROOT / name for name in ("data", "concepts", "universes", "kits", "docs")]
        found = {path for place in places for path in place.rglob("*")}
        return {path for path in found | {*ROOT.iterdir()} if "__pycache__" not in path.parts}

    before = files()
    with closing(open_database(tmp_path / "studio.db")) as connection:
        store = Store(connection)
        add_demo_video(store)
        worker = Worker(store, FUNCTIONS, demo_modules(), tmp_path)
        while worker.run_next():
            step = store.current_step(1)
            if step and step.state == "needs_approval":
                store.approve(1, step.name, store.attempt_to_approve(1, step.name).id, choice=0)
    assert files() == before


def test_damaged_files_do_not_stop_the_correction(tmp_path: Path) -> None:
    folder = tmp_path / "videos"
    folder.mkdir()
    (folder / "cut.json").write_text("{", encoding="utf-8")
    (folder / "good.json").write_text(json.dumps({"a": "C:\\x\\y", "b": "C:\\xy"}), "utf-8")
    moving.correct_paths(tmp_path, {"C:\\x": "D:\\z"})
    assert json.loads((folder / "good.json").read_text("utf-8")) == {"a": "D:\\z\\y", "b": "C:\\xy"}


def test_the_database_that_is_copied_is_whole(old: Path, new: Path) -> None:
    moving.ready()
    with closing(sqlite3.connect(new / "studio.db")) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
