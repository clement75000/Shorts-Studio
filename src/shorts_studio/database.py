"""Opens the SQLite database and keeps its tables up to date."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

# Each entry upgrades the database by one version. Never edit an entry that has been merged:
# add a new one, so that existing databases are upgraded too.
MIGRATIONS = (
    """
    CREATE TABLE projects (
        id INTEGER PRIMARY KEY,
        concept TEXT NOT NULL,
        title TEXT NOT NULL,
        language TEXT NOT NULL,
        created_at TEXT NOT NULL
    ) STRICT;

    CREATE TABLE steps (
        project_id INTEGER NOT NULL REFERENCES projects(id),
        name TEXT NOT NULL,
        position INTEGER NOT NULL,
        state TEXT NOT NULL DEFAULT 'waiting' CHECK (
            state IN ('waiting', 'running', 'needs_approval', 'done', 'failed')
            OR (state = 'unknown' AND name = 'publish')
        ),
        out_of_date INTEGER NOT NULL DEFAULT 0 CHECK (out_of_date IN (0, 1)),
        PRIMARY KEY (project_id, name),
        UNIQUE (project_id, position)
    ) STRICT;

    CREATE TABLE attempts (
        id INTEGER PRIMARY KEY,
        project_id INTEGER NOT NULL,
        step TEXT NOT NULL,
        number INTEGER NOT NULL,
        state TEXT NOT NULL DEFAULT 'running' CHECK (
            state IN ('running', 'done', 'failed')
            OR (state = 'unknown' AND step = 'publish')
        ),
        input TEXT NOT NULL CHECK (json_valid(input)),
        output TEXT CHECK (output IS NULL OR json_valid(output)),
        error TEXT,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        UNIQUE (project_id, step, number),
        FOREIGN KEY (project_id, step) REFERENCES steps(project_id, name)
    ) STRICT;

    -- Only one job at a time, for all videos together.
    CREATE UNIQUE INDEX one_running_attempt ON attempts(state) WHERE state = 'running';
    -- A video is published at most once.
    CREATE UNIQUE INDEX one_publication ON attempts(project_id)
        WHERE step = 'publish' AND state = 'done';

    CREATE TABLE approvals (
        id INTEGER PRIMARY KEY,
        project_id INTEGER NOT NULL,
        step TEXT NOT NULL,
        attempt_id INTEGER NOT NULL REFERENCES attempts(id),
        approved INTEGER NOT NULL CHECK (approved IN (0, 1)),
        note TEXT NOT NULL,
        decided_at TEXT NOT NULL,
        FOREIGN KEY (project_id, step) REFERENCES steps(project_id, name)
    ) STRICT;
    """,
    # What the owner typed to start a video, and which of several results they chose.
    """
    ALTER TABLE projects ADD COLUMN theme TEXT NOT NULL DEFAULT '';
    ALTER TABLE approvals ADD COLUMN choice INTEGER;
    """,
    # Facts that the app could not prove, and that the owner checked by hand.
    """
    CREATE TABLE checks_by_hand (
        attempt_id INTEGER NOT NULL REFERENCES attempts(id),
        claim INTEGER NOT NULL,
        note TEXT NOT NULL,
        decided_at TEXT NOT NULL,
        PRIMARY KEY (attempt_id, claim)
    ) STRICT;
    """,
    # Characters sent to each voice, because the free services have monthly limits.
    """
    CREATE TABLE voice_usage (
        month TEXT NOT NULL,
        service TEXT NOT NULL,
        voice TEXT NOT NULL,
        characters INTEGER NOT NULL,
        PRIMARY KEY (month, service, voice)
    ) STRICT;
    """,
    # What the owner's notes teach for later videos, and which notes were already read.
    """
    ALTER TABLE approvals ADD COLUMN learned INTEGER NOT NULL DEFAULT 0;
    CREATE TABLE lessons (
        id INTEGER PRIMARY KEY,
        concept TEXT NOT NULL,
        step TEXT NOT NULL,
        text TEXT NOT NULL,
        approval_id INTEGER REFERENCES approvals(id),
        created_at TEXT NOT NULL
    ) STRICT;
    """,
    # Some lessons come from the art director, and not from the owner's note.
    """
    ALTER TABLE lessons ADD COLUMN by_director INTEGER NOT NULL DEFAULT 0;
    """,
    # Which step the owner's refusal is for: a preview can need another plan, or other 3D work.
    """
    ALTER TABLE approvals ADD COLUMN redo TEXT;
    """,
    # New looks for a universe. They belong to no video, but show the scenes of one.
    """
    CREATE TABLE look_requests (
        id INTEGER PRIMARY KEY,
        universe TEXT NOT NULL,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        request TEXT NOT NULL CHECK (json_valid(request)),
        state TEXT NOT NULL DEFAULT 'waiting' CHECK (
            state IN ('waiting', 'running', 'done', 'failed')
        ),
        output TEXT CHECK (output IS NULL OR json_valid(output)),
        error TEXT,
        created_at TEXT NOT NULL
    ) STRICT;
    CREATE UNIQUE INDEX one_look_request ON look_requests(universe)
        WHERE state IN ('waiting', 'running');
    """,
    # What each conversation with Claude used, and when the limit of the plan stopped the work. The
    # value is an estimate at the prices of the API, in dollars: the owner does not pay it. The
    # step is also "looks" or "lessons", which have no attempt: then the video is the one whose
    # scenes or note were used.
    """
    CREATE TABLE claude_talks (
        id INTEGER PRIMARY KEY,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        attempt_id INTEGER REFERENCES attempts(id),
        look_request_id INTEGER REFERENCES look_requests(id),
        step TEXT NOT NULL,
        task TEXT NOT NULL,
        started_at TEXT NOT NULL,
        seconds INTEGER NOT NULL,
        turns INTEGER NOT NULL,
        ended TEXT NOT NULL CHECK (
            ended IN ('answered', 'failed', 'limit', 'stopped', 'not_known')
        ),
        complete INTEGER NOT NULL CHECK (complete IN (0, 1)),
        count INTEGER NOT NULL
    ) STRICT;
    CREATE INDEX talks_by_time ON claude_talks(started_at);
    CREATE INDEX talks_by_video ON claude_talks(project_id);

    CREATE TABLE claude_models (
        talk_id INTEGER NOT NULL REFERENCES claude_talks(id),
        model TEXT NOT NULL,
        fresh INTEGER NOT NULL,
        kept INTEGER NOT NULL,
        again INTEGER NOT NULL,
        written INTEGER NOT NULL,
        value REAL,
        PRIMARY KEY (talk_id, model)
    ) STRICT;

    CREATE TABLE claude_waits (
        id INTEGER PRIMARY KEY,
        step TEXT NOT NULL,
        reason TEXT NOT NULL,
        started_at TEXT NOT NULL,
        until TEXT NOT NULL
    ) STRICT;
    """,
)


def open_database(path: Path) -> sqlite3.Connection:
    """Opens the database, creating or upgrading it if needed. The caller closes it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10, autocommit=True)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        _upgrade(connection)
    except BaseException:
        connection.close()
        raise
    return connection


def _upgrade(connection: sqlite3.Connection) -> None:
    if connection.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS):
        return  # nothing to do, so do not make other connections wait
    with transaction(connection):
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version > len(MIGRATIONS):
            raise RuntimeError("This database was made by a newer version of Shorts Studio")
        for number, script in enumerate(MIGRATIONS[version:], version + 1):
            for statement in _statements(script):
                connection.execute(statement)
            connection.execute(f"PRAGMA user_version = {number}")


def _statements(script: str) -> Iterator[str]:
    """Splits a script, because executescript would end the transaction.

    Each statement must end its line.
    """
    statement = ""
    for line in script.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            yield statement
            statement = ""


@contextmanager
def transaction(connection: sqlite3.Connection) -> Iterator[None]:
    """Saves everything inside the block, or nothing if there is an error."""
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        connection.execute("ROLLBACK")
        raise
    connection.execute("COMMIT")
