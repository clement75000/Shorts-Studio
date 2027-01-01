"""Brings the numbers of older work into the database, from the logs of the skills.

Until 1 January 2027 the app only saved one sum for each task, in the folder of the attempt. It
has no value in dollars, and with several models nobody can say which one used what. An attempt
that is already in the database is left alone, so this can run at every start.
"""

import logging
import sqlite3
from collections.abc import Iterator, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from shorts_studio import skill_log
from shorts_studio.steps import attempt_folder
from shorts_studio.store import Store
from shorts_studio.usage import Conversation, ModelUse, Save
from shorts_studio.worker import LOOKS, looks_folder

log = logging.getLogger(__name__)


def run(store: Store, data: Path) -> int:
    """Returns how many tasks were added. A problem never stops the start of the app."""
    added = 0
    try:
        for folder, save in _not_saved(store, data):
            for entry in skill_log.read(folder):
                if talk := _read(entry):
                    save(talk)
                    added += 1
    except sqlite3.Error:
        log.exception("What Claude used before could not be read")
    return added


def _not_saved(store: Store, data: Path) -> Iterator[tuple[Path, Save]]:
    for project in store.projects():
        video = data / "videos" / str(project.id)
        for step in store.steps(project.id):
            for attempt in store.attempts(project.id, step.name):
                if not store.has_claude_use(attempt.id, None):
                    folder = attempt_folder(video, step.name, attempt.number)
                    yield folder, store.claude_use(project.id, step.name, attempt.id)
    for asked in store.look_requests():
        if not store.has_claude_use(None, asked.id):
            folder = looks_folder(data, asked.universe, asked.id)
            yield folder, store.claude_use(asked.project_id, LOOKS, look_request_id=asked.id)


def _read(entry: Mapping[str, Any]) -> Conversation | None:
    used = entry.get("usage")
    if not isinstance(used, dict):
        return None
    try:
        datetime.fromisoformat(entry["started"])
        names = used["models"]
        # The text that was kept to be read again was not counted apart.
        model = ModelUse(
            model=names[0] if len(names) == 1 else "",
            fresh=used["new"],
            kept=0,
            again=used["again"],
            written=used["written"],
            value=None,
        )
        return Conversation(
            task=entry["task"],
            started_at=entry["started"],
            seconds=used["seconds"],
            turns=used["turns"],
            ended="not_known",
            complete=not used.get("cut"),
            models=(model,),
            count=used["conversations"],
        )
    except (KeyError, TypeError, ValueError) as error:
        log.warning("What an older task used cannot be read: %r", error)
        return None
