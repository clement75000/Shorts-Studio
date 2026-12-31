"""The folder that the owner chooses, and what the app refuses."""

from pathlib import Path

import pytest

from shorts_studio import folders
from shorts_studio.cli import main
from shorts_studio.folders import Choice, FolderError


@pytest.fixture
def old(tmp_path: Path) -> Path:
    folder = tmp_path / "old"
    folder.mkdir()
    folders.save(Choice(str(folder)))
    return folder


def test_the_first_folder() -> None:
    assert folders.read() == Choice()
    folders.FIRST_CHOICE.parent.mkdir(parents=True)
    assert folders.first_choice() == folders.FIRST_CHOICE


def test_a_computer_without_this_drive(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(folders, "FIRST_CHOICE", Path("no-such-drive/x"))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.chdir(tmp_path)

    class NoDrive:
        anchor = str(tmp_path / "nothing")

    monkeypatch.setattr(folders, "FIRST_CHOICE", NoDrive())
    assert folders.first_choice() == tmp_path / "Videos" / "Shorts-Studio"


def test_a_missing_folder_is_never_made_again(old: Path) -> None:
    assert folders.current().database == old / "studio.db"
    old.rmdir()
    with pytest.raises(FolderError, match="Connect its drive"):
        folders.current()
    assert not old.exists()


def test_unreadable_settings_are_not_guessed() -> None:
    folders.SETTINGS.parent.mkdir(parents=True)
    folders.SETTINGS.write_text("{", encoding="utf-8")
    with pytest.raises(FolderError, match="cannot be read"):
        folders.read()


def test_a_wish_is_noted_and_cancelled(old: Path, tmp_path: Path) -> None:
    target = tmp_path / "a new" / "place"
    assert folders.ask_for_move(f' "{target}" ') == target.resolve()
    assert folders.read() == Choice(str(old), str(target.resolve()))
    assert not target.exists()  # nothing happens before the next start
    folders.cancel_move()
    assert folders.read() == Choice(str(old))


def test_what_is_refused(old: Path, tmp_path: Path, monkeypatch) -> None:
    full, file = tmp_path / "full", tmp_path / "file.txt"
    full.mkdir()
    (full / "holiday.jpg").write_bytes(b"x")
    file.write_bytes(b"x")
    refused = {
        "": "whole path",
        "Videos": "whole path",
        str(old): "already",
        str(old / "inside"): "inside the folder of now",
        str(tmp_path): "inside the folder of now",
        str(folders.PROJECT / "data"): "outside the project",
        str(full): "not empty",
        str(file): "a file",
    }
    for path, reason in refused.items():
        with pytest.raises(FolderError, match=reason):
            folders.ask_for_move(path)
    monkeypatch.setattr(folders, "SPARE", 10**18)
    with pytest.raises(FolderError, match="GB free"):
        folders.ask_for_move(str(tmp_path / "new"))
    assert folders.read() == Choice(str(old))


def test_a_folder_that_cannot_be_written(old: Path, tmp_path: Path, monkeypatch) -> None:
    def refuse(*_args, **_options):
        raise PermissionError("Access is denied")

    monkeypatch.setattr(Path, "mkdir", refuse)
    with pytest.raises(FolderError, match="Access is denied"):
        folders.check(str(tmp_path / "new"), Choice(str(old)))


def test_the_command(old: Path, tmp_path: Path, capsys) -> None:
    assert main(["folder"]) == 0
    assert str(old) in capsys.readouterr().out
    assert main(["folder", "nowhere"]) == 1
    assert "whole path" in capsys.readouterr().out
    assert main(["folder", str(tmp_path / "new")]) == 0
    assert "at the next start" in capsys.readouterr().out
    assert main(["folder"]) == 0
    assert str(tmp_path / "new") in capsys.readouterr().out
