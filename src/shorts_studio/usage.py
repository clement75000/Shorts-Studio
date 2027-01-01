"""What Claude's work costs of the plan, and which tasks a lighter model can do.

Claude Code says at the end of each conversation how much it used. The Claude module notes it here,
and `skill_log.py` saves it with the task, so that the owner sees where the plan goes. This is only
information: a problem here never stops a step.
"""

import logging
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

log = logging.getLogger(__name__)

# The names of Claude Code, and ours.
COUNTED = {
    "input_tokens": "new",
    "cache_creation_input_tokens": "new",
    "cache_read_input_tokens": "again",  # sent before in the same conversation, so it costs less
    "output_tokens": "written",
}
NUMBERS = ("conversations", "turns", "seconds", "new", "again", "written")

type Usage = dict[str, Any]

_found: ContextVar[list[Usage] | None] = ContextVar("usage_found", default=None)
_light: ContextVar[bool] = ContextVar("light_work", default=False)


@contextmanager
def collect() -> Iterator[list[Usage]]:
    """Gives what the conversations in the block used."""
    found: list[Usage] = []
    before = _found.set(found)
    try:
        yield found
    finally:
        _found.reset(before)


@contextmanager
def light(is_light: bool = True) -> Iterator[None]:
    """The work in the block is simple, so a smaller model does it and saves the plan."""
    before = _light.set(is_light)
    try:
        yield
    finally:
        _light.reset(before)


def is_light() -> bool:
    return _light.get()


def note(result: Mapping[str, Any]) -> None:
    """The last event of a conversation."""
    told, models = result.get("usage"), result.get("modelUsage")
    made: Usage = dict.fromkeys(NUMBERS, 0) | {"conversations": 1}
    made["turns"] = _whole(result.get("num_turns"))
    made["seconds"] = round(_whole(result.get("duration_ms")) / 1000)
    for theirs, ours in COUNTED.items():
        made[ours] += _whole(told.get(theirs)) if isinstance(told, dict) else 0
    made["models"] = sorted(map(str, models)) if isinstance(models, dict) else []
    log.info("Claude used: %s", made)
    found = _found.get()
    if found is not None:
        found.append(made)


def add_up(parts: Sequence[Usage | None]) -> Usage | None:
    """One sum, or nothing if there is nothing to add."""
    known = [part for part in parts if part]
    if not known:
        return None
    total: Usage = {name: sum(_whole(part.get(name)) for part in known) for name in NUMBERS}
    return total | {"models": sorted({name for part in known for name in part.get("models", [])})}


def describe(used: Usage | None) -> str:
    """One line for the owner. Empty if nothing is known."""
    if not used or not any(used.get(name) for name in ("new", "again", "written")):
        return ""
    minutes = max(1, round(used["seconds"] / 60))
    count = used["conversations"]
    text = f"Claude: {used['new']:,} tokens read, {used['written']:,} written"
    if used["again"]:
        text += f", {used['again']:,} read again at a lower cost"
    text += f". {count} conversation{'s' * (count != 1)}, {minutes} min"
    return f"{text}, with {', '.join(used['models'])}" if used["models"] else text


def _whole(value: Any) -> int:
    return int(value) if isinstance(value, int | float) else 0
