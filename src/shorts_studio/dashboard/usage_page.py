"""The Usage page: what Claude used, in words, bars and tables.

The app draws the charts itself, as plain shapes whose sizes are percentages. The page may not load
or run anything else (see `security.py`).
"""

import math
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import urlencode

from shorts_studio import usage_report as report
from shorts_studio.skill_log import TASKS
from shorts_studio.store import ClaudeTalk
from shorts_studio.usage_report import Stretch, Sum

PERIODS = {"7": "7 days", "30": "30 days", "month": "This month", "all": "All"}
SHOWS = {"value": "Value", "tokens": "Tokens"}
USUAL = {"period": "30", "series": "", "model": "", "show": "value", "video": ""}
NOT_KNOWN = "Not known"
# The steps and tasks that are not in the lists of the pipeline and of the skills.
OTHER_STEPS = {"looks": "New looks", "lessons": "Lessons"}
OTHER_TASKS = {
    "fact_research": "Searches the web for facts and their sources",
    "fact_review": "Judges each fact from the pages that the app opened",
    "lessons": "Reads your notes, to learn for later videos",
    "": "Other questions",
}
COLOURS = 3  # models with their own colour. The others share one


# --- Words ----------------------------------------------------------------------------------


def money(value: float) -> str:
    if 0 < value < 0.01:
        return "under $0.01"
    return f"${value:,.0f}" if value >= 1000 else f"${value:,.2f}"


def value_of(total: Sum) -> str:
    return money(total.value) if total.has_value else NOT_KNOWN


def short(count: float) -> str:
    """A number of tokens, such as 48.2K."""
    for size, letter in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        # 999,960 would be 1000.0K
        if count >= size * 0.99995:
            return f"{count / size:.1f}{letter}"
    return f"{count:,.0f}"


def length(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 1:
        return "under 1 min" if seconds else "0 min"
    return f"{minutes // 60} h {minutes % 60:02} min" if minutes >= 60 else f"{minutes} min"


def task_name(task: str) -> str:
    return TASKS[task].work if task in TASKS else OTHER_TASKS.get(task, task)


def model_name(model: str) -> str:
    """Such as "Opus 5.6" for claude-opus-5-6. An unusual name stays as it is."""
    parts = model.removeprefix("claude-").split("-")
    if not model:
        return NOT_KNOWN
    numbers = [part for part in parts[1:] if part.isdigit() and len(part) < 3]
    if model.startswith("claude-") and parts[0].isalpha() and numbers:
        return f"{parts[0].title()} {'.'.join(numbers)}"
    return model


def _share(part: float) -> str:
    return "< 1%" if 0 < part < 0.005 else f"{part:.0%}"


def _day(day: date) -> str:
    return f"{day.day} {day:%b}"


def _name(one: Stretch) -> str:
    if one.kind == "month":
        return f"{one.first:%b %Y}"
    return _day(one.first) if one.kind == "day" else f"Week of {_day(one.first)}"


# --- What the page shows --------------------------------------------------------------------


@dataclass(frozen=True)
class Choice:
    """A link that shows something else, and keeps the other choices."""

    name: str
    address: str
    is_on: bool


@dataclass(frozen=True)
class Part:
    """A piece of a bar, in percent of it."""

    colour: int
    start: float
    size: float


@dataclass(frozen=True)
class Column:
    name: str
    label: str  # empty if there is no room for it
    height: float  # in percent of the chart
    parts: list[Part]
    hint: str
    total: Sum


@dataclass(frozen=True)
class Key:
    """A model in the legend."""

    name: str
    colour: int


@dataclass(frozen=True)
class Row:
    name: str
    total: Sum
    width: float  # of its bar, in percent of the longest one
    share: str = ""
    address: str = ""
    colour: int = 1
    step: str = ""
    tries: int = 0
    per_second: str = ""
    note: str = ""
    rows: list[Row] = field(default_factory=list)


@dataclass(frozen=True)
class UsagePage:
    filters: dict[str, list[Choice]]
    show: str
    video: str  # the title, if only one video is shown
    video_address: str
    everything: str  # the address without the choice of a video
    total: Sum
    change: str
    usual: str
    columns: list[Column]
    top: list[str]  # the highest line of the chart, and the one in the middle
    legend: list[Key]
    videos: list[Row]
    steps: list[Row]
    models: list[Row]
    is_empty: bool  # nothing was ever used


def build(
    talks: Sequence[ClaudeTalk],
    asked: Mapping[str, str],
    series: Mapping[str, str],
    finished: Collection[int],
    seconds_of: Callable[[int], float | None],
    today: date,
) -> UsagePage:
    """`series` has the name of each concept, `finished` the videos that the owner approved, and
    `seconds_of` the length of a finished video."""
    models = sorted(report.by_model(talks).items(), key=lambda item: _weight(item[1]), reverse=True)
    titles = {one.project_id: one.title for one in report.of_videos(talks)}
    chosen = _choices(asked, {one.concept for one in talks}, {name for name, _ in models}, titles)
    show = chosen["show"]

    def size(total: Sum) -> float:
        return total.value if show == "value" else total.tokens

    colours = {name: min(place, COLOURS + 1) for place, (name, _) in enumerate(models, 1)}
    if "" in colours:
        colours[""] = COLOURS + 1
    shown = [one for one in talks if chosen["series"] in ("", one.concept)]
    if chosen["model"]:
        shown = report.only_model(shown, chosen["model"])
    of_videos = report.of_videos(shown)
    usual = _usual(of_videos, finished)
    if chosen["video"]:
        shown = [one for one in of_videos if str(one.project_id) == chosen["video"]]
    period = report.periods(today)[chosen["period"]]
    now = [one for one in shown if period.holds(one)]
    total = report.add_up(now)
    columns, top = _columns(now, period, colours, size, show)
    present = {colours[name] for name in report.by_model(now)}
    legend = [Key(model_name(name), colours[name]) for name, _ in models[:COLOURS] if name]
    if COLOURS + 1 in present:
        legend.append(Key("Other, or not known", COLOURS + 1))
    return UsagePage(
        filters=_filters(chosen, series, talks, [name for name, _ in models]),
        show=show,
        video=titles[int(chosen["video"])] if chosen["video"] else "",
        video_address=f"/videos/{chosen['video']}",
        everything=_address(chosen, video=""),
        total=total,
        change=_change(talks, shown, chosen["period"], period, total, size),
        usual=usual,
        columns=columns,
        top=top,
        legend=[key for key in legend if key.colour in present],
        videos=_video_rows(report.of_videos(now), chosen, size, seconds_of, finished),
        steps=_step_rows(now, size),
        models=_model_rows(now, colours, size),
        is_empty=not talks,
    )


def _weight(total: Sum) -> tuple[float, int]:
    return total.value, total.tokens


def _choices(
    asked: Mapping[str, str], series: set[str], models: set[str], videos: Collection[int]
) -> dict[str, str]:
    """What the address asks for. Anything unknown becomes the usual choice."""
    known = {
        "period": PERIODS,
        "show": SHOWS,
        "series": series,
        "model": models,
        "video": {str(video) for video in videos},
    }
    return {
        name: asked[name] if asked.get(name) in known[name] else usual
        for name, usual in USUAL.items()
    }


def _address(chosen: Mapping[str, str], **changes: str) -> str:
    kept = {n: v for n, v in (chosen | changes).items() if v != USUAL[n]}
    return f"/usage?{urlencode(kept)}" if kept else "/usage"


def _filters(
    chosen: Mapping[str, str],
    series: Mapping[str, str],
    talks: Sequence[ClaudeTalk],
    models: Sequence[str],
) -> dict[str, list[Choice]]:
    used = sorted({one.concept for one in talks if one.concept})
    names = {
        "period": PERIODS,
        "series": {"": "All series"} | {id: series.get(id, id) for id in used},
        "model": {"": "All models"} | {name: model_name(name) for name in models if name},
        "show": SHOWS,
    }
    return {
        what: [
            Choice(name, _address(chosen, **{what: value}), chosen[what] == value)
            for value, name in values.items()
        ]
        for what, values in names.items()
        if len(values) > 2 or what == "show"  # one series or one model is no choice
    }


def _usual(talks: Sequence[ClaudeTalk], finished: Collection[int]) -> str:
    """The usual value of a finished video, whatever the period is."""
    videos = report.grouped(talks, lambda one: one.project_id)
    sums = {video: report.add_up(found) for video, found in videos.items() if video in finished}
    usual = report.usual_value(sums)
    return f"{money(usual[0])} from {usual[1]} finished" if usual else ""


def _change(
    talks: Sequence[ClaudeTalk],
    shown: Sequence[ClaudeTalk],
    name: str,
    period: report.Period,
    total: Sum,
    size: Callable[[Sum], float],
) -> str:
    """Compared with the same number of days before. Empty if the app did not count then."""
    before = report.period_before(name, period)
    if before is None or not talks or report.day_of(talks[0]) > before.first:
        return ""
    earlier = report.add_up(one for one in shown if before.holds(one))
    if not size(earlier) or earlier.unpriced:
        return ""
    times = size(total) / size(earlier)
    than = "the same days of last month" if name == "month" else f"the {name} days before"
    if 0.95 < times < 1.05:
        return f"About the same as {than}"
    if times >= 3:
        return f"{times:.0f} times as much as {than}"
    return f"{abs(times - 1):.0%} {'more' if times > 1 else 'less'} than {than}"


# --- The chart ------------------------------------------------------------------------------


def _round_top(highest: float) -> float:
    """The end of the scale: 1, 2 or 5 with zeros, or a bit under."""
    if highest <= 0:
        return 1
    size = 10.0 ** math.floor(math.log10(highest))
    return next(size * step for step in (1, 2, 4, 5, 10) if highest <= size * step * 1.000001)


def _columns(
    talks: Sequence[ClaudeTalk],
    period: report.Period,
    colours: Mapping[str, int],
    size: Callable[[Sum], float],
    show: str,
) -> tuple[list[Column], list[str]]:
    found = [(one, here, report.add_up(here)) for one, here in report.over_time(talks, period)]
    highest = max((size(total) for _, _, total in found), default=0)
    top = _round_top(highest)
    # Whole dollars, such as $200, if the line in the middle is whole too
    whole = top >= 2
    say = (lambda size: f"${size:,.0f}" if whole else money(size)) if show == "value" else short
    every = max(1, math.ceil(len(found) / 8))  # a name under each column would not fit
    columns = []
    for place, (one, here, total) in enumerate(found):
        sizes: dict[int, float] = {}
        names = []
        for name, used in sorted(report.by_model(here).items(), key=lambda m: colours[m[0]]):
            sizes[colours[name]] = sizes.get(colours[name], 0) + size(used)
            names.append(f"{model_name(name)}: {value_of(used)}, {short(used.tokens)} tokens")
        parts, start = [], 100.0
        for colour, part in sizes.items():
            share = 100 * part / size(total) if size(total) else 0
            start -= share
            parts.append(Part(colour, round(max(0, start), 2), round(share, 2)))
        columns.append(
            Column(
                name=_name(one),
                label=(_name(one).removeprefix("Week of ") if place % every == 0 else ""),
                height=round(100 * size(total) / top, 2),
                parts=parts,
                hint="\n".join([_name(one), *(names or ["Nothing"])]),
                total=total,
            )
        )
    return columns, [say(top), say(top / 2)]


# --- The lists ------------------------------------------------------------------------------


def _rows(
    sums: Sequence[tuple[Mapping[str, object], Sum]], size: Callable[[Sum], float]
) -> list[Row]:
    """The largest first, with bars that can be compared."""
    ordered = sorted(sums, key=lambda item: (-size(item[1]), -item[1].tokens))
    longest = max((size(total) for _, total in ordered), default=0) or 1
    whole = sum(size(total) for _, total in ordered) or 1
    return [
        Row(
            total=total,
            width=round(100 * size(total) / longest, 2),
            share=_share(size(total) / whole),
            **about,
        )
        for about, total in ordered
    ]


def _video_rows(
    talks: Sequence[ClaudeTalk],
    chosen: Mapping[str, str],
    size: Callable[[Sum], float],
    seconds_of: Callable[[int], float | None],
    finished: Collection[int],
) -> list[Row]:
    if chosen["video"]:
        return []
    found = []
    for video, here in report.grouped(talks, lambda one: one.project_id).items():
        total = report.add_up(here)
        seconds = seconds_of(video) if video in finished and total.can_compare else None
        about = {
            "name": here[0].title,
            "address": _address(chosen, video=str(video)),
            "tries": report.tries(here),
            "per_second": money(total.value / seconds) if seconds else "",
            "note": "Finished" if video in finished else "In progress",
        }
        found.append((about, total))
    return _rows(found, size)


def _step_rows(talks: Sequence[ClaudeTalk], size: Callable[[Sum], float]) -> list[Row]:
    found = []
    for step, here in report.grouped(talks, lambda one: one.step).items():
        tasks = report.grouped(here, lambda one: one.talk.task)
        inside = [
            ({"name": task_name(task)}, report.add_up(talks_of)) for task, talks_of in tasks.items()
        ]
        about = {
            "name": OTHER_STEPS.get(step, ""),
            "step": step,
            "tries": report.tries(here),
            "rows": _rows(inside, size),
        }
        found.append((about, report.add_up(here)))
    return _rows(found, size)


def _model_rows(
    talks: Sequence[ClaudeTalk], colours: Mapping[str, int], size: Callable[[Sum], float]
) -> list[Row]:
    return _rows(
        [
            ({"name": model_name(name), "colour": colours[name]}, total)
            for name, total in report.by_model(talks).items()
        ],
        size,
    )
