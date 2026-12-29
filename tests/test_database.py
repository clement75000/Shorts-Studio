import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from shorts_studio import database
from shorts_studio.database import MIGRATIONS, open_database, transaction


def test_database_is_created_once_and_can_be_opened_again(tmp_path: Path) -> None:
    path = tmp_path / "new folder" / "studio.db"
    for _ in range(2):
        with closing(open_database(path)) as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)
            assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_failed_upgrade_changes_nothing(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "studio.db"
    open_database(path).close()
    broken = "CREATE TABLE extra (id INTEGER);\nCREATE TABLE projects (id INTEGER);"
    monkeypatch.setattr(database, "MIGRATIONS", (*MIGRATIONS, broken))
    with pytest.raises(sqlite3.OperationalError, match="already exists"):
        open_database(path)
    monkeypatch.undo()
    with closing(open_database(path)) as db:
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'extra'").fetchone()


def test_database_from_a_newer_app_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "studio.db"
    with closing(open_database(path)) as db:
        db.execute(f"PRAGMA user_version = {len(MIGRATIONS) + 1}")
    with pytest.raises(RuntimeError, match="newer version"):
        open_database(path)


def test_error_in_a_transaction_undoes_everything(tmp_path: Path) -> None:
    insert = "INSERT INTO projects (concept, title, language, created_at) VALUES ('a','b','en','')"
    with closing(open_database(tmp_path / "studio.db")) as db:
        with pytest.raises(ZeroDivisionError), transaction(db):
            db.execute(insert)
            _ = 1 / 0
        assert db.execute("SELECT count(*) FROM projects").fetchone()[0] == 0
