"""Adds up what Claude used: over time, and by video, step and model.

It only counts. The words and the drawing are in `dashboard/usage_page.py`.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from statistics import median

from shorts_studio.lessons import LESSONS
from shorts_studio.store import ClaudeTalk
from shorts_studio.worker import LOOKS

OUTSIDE = (LOOKS, LESSONS)  # work that belongs to no video
DAYS_IN_COLUMNS = 31
WEEKS_IN_COLUMNS = 26
# A video is compared with others only if nearly all of its work has a value.
KNOWN_ENOUGH = 0.9


@dataclass
class Sum:
    """What some conversations used together."""

    value: float = 0  # in dollars, of the work whose price is known
    fresh: int = 0
    kept: int = 0
    again: int = 0
    written: int = 0
    seconds: int = 0
    talks: int = 0
    cut: int = 0  # conversations whose end is not known
    unpriced: int = 0  # tokens without a value

    def add(self, one: ClaudeTalk) -> None:
        self.seconds += one.talk.seconds
        self.talks += one.talk.count
        self.cut += not one.talk.complete
        for model in one.talk.models:
            self.fresh += model.fresh
            self.kept += model.kept
            self.again += model.again
            self.written += model.written
            if model.value is None:
                self.unpriced += model.fresh + model.kept + model.again + model.written
            else:
                self.value += model.value

    @property
    def read(self) -> int:
        return self.fresh + self.kept

    @property
    def tokens(self) -> int:
        return self.read + self.again + self.written

    @property
    def has_value(self) -> bool:
        return self.unpriced == 0 or self.unpriced < self.tokens

    @property
    def can_compare(self) -> bool:
        return self.tokens > 0 and self.unpriced <= (1 - KNOWN_ENOUGH) * self.tokens


def add_up(talks: Iterable[ClaudeTalk]) -> Sum:
    total = Sum()
    for one in talks:
        total.add(one)
    return total


def grouped[Key](
    talks: Iterable[ClaudeTalk], key: Callable[[ClaudeTalk], Key]
) -> dict[Key, list[ClaudeTalk]]:
    groups: dict[Key, list[ClaudeTalk]] = {}
    for one in talks:
        groups.setdefault(key(one), []).append(one)
    return groups


# --- What the owner chose to see ------------------------------------------------------------


@dataclass(frozen=True)
class Period:
    """Days on the owner's computer, the last one included."""

    first: date | None  # none: from the beginning
    last: date

    def holds(self, one: ClaudeTalk) -> bool:
        day = day_of(one)
        return (self.first is None or self.first <= day) and day <= self.last


def periods(today: date) -> dict[str, Period]:
    return {
        "7": Period(today - timedelta(days=6), today),
        "30": Period(today - timedelta(days=29), today),
        "month": Period(today.replace(day=1), today),
        "all": Period(None, today),
    }


def period_before(name: str, period: Period) -> Period | None:
    """The same number of days before it. For a month, the same days of the month before."""
    if period.first is None:
        return None
    last = period.first - timedelta(days=1)
    if name == "month":
        first = last.replace(day=1)
        return Period(first, min(last, first + (period.last - period.first)))
    return Period(period.first - (period.last - period.first) - timedelta(days=1), last)


def day_of(one: ClaudeTalk) -> date:
    return datetime.fromisoformat(one.talk.started_at).astimezone().date()


def only_model(talks: Iterable[ClaudeTalk], model: str) -> list[ClaudeTalk]:
    """The conversations where this model worked, with what it used there."""
    found = []
    for one in talks:
        models = tuple(use for use in one.talk.models if use.model == model)
        if models:
            found.append(replace(one, talk=replace(one.talk, models=models)))
    return found


def by_model(talks: Sequence[ClaudeTalk]) -> dict[str, Sum]:
    names = {use.model for one in talks for use in one.talk.models}
    return {name: add_up(only_model(talks, name)) for name in names}


# --- Over time ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Stretch:
    """A day, a week or a month of the chart."""

    first: date
    last: date
    kind: str  # day, week or month


def stretches(first: date, last: date) -> list[Stretch]:
    """Days as long as they fit in the chart, then weeks, then months."""
    if (last - first).days < DAYS_IN_COLUMNS:
        kind = "day"
    elif (last - first).days < 7 * WEEKS_IN_COLUMNS:
        kind, first = "week", first - timedelta(days=first.weekday())
    else:
        kind, first = "month", first.replace(day=1)
    found = []
    while first <= last:
        if kind == "month":
            following = (first + timedelta(days=31)).replace(day=1)
        else:
            following = first + timedelta(days=1 if kind == "day" else 7)
        found.append(Stretch(first, following - timedelta(days=1), kind))
        first = following
    return found


def over_time(
    talks: Sequence[ClaudeTalk], period: Period
) -> list[tuple[Stretch, list[ClaudeTalk]]]:
    days = grouped(talks, day_of)
    if period.first is None and not days:
        return []
    return [
        (
            one,
            [talk for day, found in days.items() if one.first <= day <= one.last for talk in found],
        )
        for one in stretches(period.first or min(days), period.last)
    ]


# --- Videos ---------------------------------------------------------------------------------


def of_videos(talks: Iterable[ClaudeTalk]) -> list[ClaudeTalk]:
    return [one for one in talks if one.step not in OUTSIDE]


def tries(talks: Iterable[ClaudeTalk]) -> int:
    """The attempts in which Claude worked."""
    return len({one.attempt_id for one in talks})


def usual_value(videos: Mapping[int, Sum]) -> tuple[float, int] | None:
    """The value of a video in the middle of the others, and how many there are. One very
    expensive video does not change it, as it would change an average."""
    values = [one.value for one in videos.values() if one.can_compare]
    return (median(values), len(values)) if values else None
