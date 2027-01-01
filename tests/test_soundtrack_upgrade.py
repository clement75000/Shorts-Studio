"""Older series get the soundtrack step once, with a copy of their file."""

from contextlib import closing
from pathlib import Path

import pytest

from shorts_studio.database import open_database
from shorts_studio.folders import Folders
from shorts_studio.soundtrack_upgrade import run
from shorts_studio.store import Store

OLD = 'steps = [\n  "voice",\n  "texts", # a note\n  "preview",\n  "render",\n]\n'


@pytest.fixture
def home(tmp_path: Path) -> Folders:
    for name, text in {
        "old": OLD,
        "new": OLD.replace('  "preview"', '  "soundtrack",\n  "preview"'),
        "marbles": 'steps = [\n  "preview",\n  "render",\n]\n',
        "broken": "steps = [",
    }.items():
        (tmp_path / "concepts" / name).mkdir(parents=True)
        (tmp_path / "concepts" / name / "concept.toml").write_text(text, encoding="utf-8")
    return Folders(tmp_path)


def _text(home: Folders, name: str) -> str:
    return (home.concepts / name / "concept.toml").read_text(encoding="utf-8")


def test_an_older_series_gets_the_step_once(home: Folders) -> None:
    others = {name: _text(home, name) for name in ("new", "marbles", "broken")}
    assert run(home) == ["old"]
    assert _text(home, "old") == OLD.replace('  "preview"', '  "soundtrack",\n  "preview"')
    assert others == {name: _text(home, name) for name in others}
    backup = home.data / "backups" / "concepts" / "old-before-soundtrack.toml"
    assert backup.read_text(encoding="utf-8") == OLD
    (home.concepts / "old" / "concept.toml").write_text(OLD, encoding="utf-8")
    assert run(home) == []  # the owner took it away, and it stays away
    assert _text(home, "old") == OLD


def test_its_open_videos_get_the_step_too(home: Folders) -> None:
    steps = ["voice", "texts", "preview", "render"]
    with closing(open_database(home.database)) as connection:
        store = Store(connection)
        fresh, tried, approved = (store.create_project("old", "Hall", steps) for _ in range(3))
        for video in (tried, approved):
            for step in ("voice", "texts", "preview"):
                store.finish(store.start(video, step), {})
        store.approve(approved, "preview", store.attempts(approved, "preview")[-1].id)
        run(home)
        names = {v: [s.name for s in store.steps(v)] for v in (fresh, tried, approved)}
        assert names[fresh] == names[tried] == ["voice", "texts", "soundtrack", "preview", "render"]
        assert names[approved] == steps  # its preview has the sound that the owner approved
        assert store.step(tried, "preview").out_of_date
        assert store.next_job(skip=["voice"]) == (tried, "soundtrack")
