"""What Claude's work costs of the plan, and which tasks a lighter model can do.

Claude Code says at the end of each conversation how much it used. The Claude module measures each
one with a `Meter`. `skill_log.py` saves the sum with the task, and the store keeps one row for
each conversation. This is only information: a problem here never stops a step.

The value in dollars is Claude Code's own estimate, at the prices of the API. The owner uses a plan,
so it is never what they paid. It is only good to compare the work.
"""

import logging
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from shorts_studio.modules import Paused, PlanLimit

log = logging.getLogger(__name__)

# Our names, with those of Claude Code: in a message, and in its sum for each model.
COUNTED = {
    "fresh": ("input_tokens", "inputTokens"),
    "kept": ("cache_creation_input_tokens", "cacheCreationInputTokens"),  # to be read again
    "again": ("cache_read_input_tokens", "cacheReadInputTokens"),  # sent before, so it costs less
    "written": ("output_tokens", "outputTokens"),
}
# The sums of a task: "new" is fresh and kept together.
NUMBERS = ("conversations", "turns", "seconds", "new", "again", "written", "cut")

type Usage = dict[str, Any]

_found: ContextVar[list[Usage] | None] = ContextVar("usage_found", default=None)
_light: ContextVar[bool] = ContextVar("light_work", default=False)
_task: ContextVar[str] = ContextVar("usage_task", default="")


@dataclass(frozen=True)
class ModelUse:
    """What one model did in a conversation, in tokens."""

    model: str  # empty if Claude Code did not name it
    fresh: int
    kept: int
    again: int
    written: int
    value: float | None  # in dollars, or nothing if Claude Code knows no price


@dataclass(frozen=True)
class Conversation:
    task: str
    started_at: str
    seconds: int
    turns: int
    ended: str  # answered, failed, limit or stopped
    complete: bool  # if not, what Claude wrote and its value are not known
    models: tuple[ModelUse, ...]
    count: int = 1  # more only for older work, which was saved as one sum


type Save = Callable[[Conversation], None]
_save: ContextVar[Save | None] = ContextVar("usage_save", default=None)


@contextmanager
def recorded(save: Save) -> Iterator[None]:
    """Each conversation in the block is given to `save`."""
    before = _save.set(save)
    try:
        yield
    finally:
        _save.reset(before)


@contextmanager
def about(task: str) -> Iterator[None]:
    """The task that the conversations in the block are for."""
    before = _task.set(task)
    try:
        yield
    finally:
        _task.reset(before)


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


class Meter:
    """Measures one conversation, from its first event to its end."""

    def __init__(self) -> None:
        self._started_at = datetime.now(UTC).isoformat(timespec="milliseconds")
        self._clock = time.monotonic()
        self._results: list[Mapping[str, Any]] = []
        self._messages: dict[str, tuple[str, Mapping[str, Any]]] = {}

    def event(self, event: Mapping[str, Any]) -> None:
        if event.get("type") == "result":
            self._results.append(event)
        message = event.get("message")
        if event.get("type") == "assistant" and isinstance(message, dict):
            told = message.get("usage")
            if isinstance(told, dict):
                # One answer can come in several messages, which repeat the same numbers.
                name = str(message.get("id") or len(self._messages))
                self._messages[name] = (str(message.get("model") or ""), told)

    def close(self, error: BaseException | None = None) -> None:
        """Saves what was used. The error says why the conversation ended, if it has no answer."""
        try:
            self._close(error)
        except Exception:
            log.exception("What Claude used could not be noted")

    def _close(self, error: BaseException | None) -> None:
        if not self._results and not self._messages:
            return  # Claude did nothing
        models = self._from_results()
        # After a crash, the result can be there with only zeros.
        complete = bool(self._results) and (_tokens(models) > 0 or not self._messages)
        if not complete:
            models = self._from_messages()
        seconds = sum(_whole(result.get("duration_ms")) for result in self._results) / 1000
        talk = Conversation(
            task=_task.get(),
            started_at=self._started_at,
            seconds=round(seconds if complete else time.monotonic() - self._clock),
            turns=sum(_whole(result.get("num_turns")) for result in self._results),
            ended=_ending(error),
            complete=complete,
            models=models,
        )
        log.info("Claude used: %s", talk)
        if (found := _found.get()) is not None:
            found.append(_summed(talk))
        if save := _save.get():
            save(talk)

    def _from_results(self) -> tuple[ModelUse, ...]:
        """The sums for each model also hold the helpers of Claude Code, such as the one that reads
        web pages. They grow from one result to the next, so only the last ones count."""
        told = [one for result in self._results if (one := _by_model(result.get("modelUsage")))]
        if told and _tokens(told[-1]):
            return told[-1]
        parts = [result.get("usage") for result in self._results]
        names = {name for result in self._results for name in _names(result.get("modelUsage"))}
        name = names.pop() if len(names) == 1 else ""
        counts = [_counted(part, 0) for part in parts if isinstance(part, dict)]
        sums = {key: sum(count[key] for count in counts) for key in COUNTED}
        return (ModelUse(name, **sums, value=None),) if any(sums.values()) else ()

    def _from_messages(self) -> tuple[ModelUse, ...]:
        """What was sent until the conversation was cut. Claude Code only says at the end how much
        was written."""
        found: dict[str, ModelUse] = {}
        for model, told in self._messages.values():
            one = ModelUse(model, **_counted(told, 0) | {"written": 0}, value=None)
            found[model] = _joined(found[model], one) if model in found else one
        return tuple(found.values())


def _names(told: Any) -> list[str]:
    return [str(name) for name in told] if isinstance(told, dict) else []


def _by_model(told: Any) -> tuple[ModelUse, ...]:
    found: dict[str, ModelUse] = {}
    for name, sums in told.items() if isinstance(told, dict) else ():
        if not isinstance(sums, dict):
            continue
        cost = sums.get("costUSD")
        priced = isinstance(cost, int | float) and cost > 0 and sums.get("costBasis") != "unknown"
        model = str(sums.get("canonicalModel") or name)
        one = ModelUse(model, **_counted(sums, 1), value=float(cost) if priced else None)
        found[model] = _joined(found[model], one) if model in found else one
    return tuple(found.values())


def _counted(told: Mapping[str, Any], names: int) -> dict[str, int]:
    return {ours: _whole(told.get(theirs[names])) for ours, theirs in COUNTED.items()}


def _joined(first: ModelUse, second: ModelUse) -> ModelUse:
    sums = {key: getattr(first, key) + getattr(second, key) for key in COUNTED}
    values = [one.value for one in (first, second) if one.value is not None]
    return ModelUse(first.model, **sums, value=sum(values) if values else None)


def _tokens(models: Sequence[ModelUse]) -> int:
    return sum(getattr(one, key) for one in models for key in COUNTED)


def _ending(error: BaseException | None) -> str:
    if error is None:
        return "answered"
    if isinstance(error, PlanLimit):
        return "limit"
    return "failed" if isinstance(error, Exception) and not isinstance(error, Paused) else "stopped"


def _summed(talk: Conversation) -> Usage:
    """One conversation, as the log of the skills adds them up."""
    return {
        "conversations": 1,
        "turns": talk.turns,
        "seconds": talk.seconds,
        "new": sum(one.fresh + one.kept for one in talk.models),
        "again": sum(one.again for one in talk.models),
        "written": sum(one.written for one in talk.models),
        "cut": 0 if talk.complete else 1,
        "models": sorted(one.model for one in talk.models if one.model),
    }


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
    if used["models"]:
        text += f", with {', '.join(used['models'])}"
    if cut := used.get("cut"):
        text += f". {cut} of them cut short, so what Claude wrote there is not counted"
    return text


def _whole(value: Any) -> int:
    return int(value) if isinstance(value, int | float) else 0
