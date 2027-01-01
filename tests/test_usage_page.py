"""The Usage page: what it counts, and the words that it uses."""

from contextlib import closing
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from shorts_studio import usage_report as report
from shorts_studio.dashboard import usage_page
from shorts_studio.dashboard.app import create_app
from shorts_studio.database import open_database
from shorts_studio.store import ClaudeTalk, Store
from shorts_studio.usage import Conversation, ModelUse
from shorts_studio.usage_report import Sum

TODAY = date(2027, 3, 31)


def talk(
    value: float | None = 1.0, day: date = TODAY, *, step="idea", video=1, model="big", **more
) -> ClaudeTalk:
    """A conversation at noon, by the clock of this computer."""
    at = datetime(day.year, day.month, day.day, 12).astimezone(UTC).isoformat()
    use = ModelUse(model, 10, 20, 300, 40, value)
    said = Conversation("ideas", at, 60, 2, "answered", True, (use,))
    about = {"id": 1, "title": f"Video {video}", "concept": "one", "attempt_id": 1, "number": 1}
    return ClaudeTalk(**(about | more), project_id=video, step=step, talk=said)


def build(talks, asked=None, finished=(), seconds=None) -> usage_page.UsagePage:
    return usage_page.build(
        talks, asked or {}, {"one": "Series One"}, finished, lambda _: seconds, TODAY
    )


def test_an_unknown_price_is_never_zero() -> None:
    page = build([talk(None, video=1), talk(2.0, video=2)])
    assert (page.total.value, page.total.unpriced) == (2.0, 370)
    words = {row.name: usage_page.value_of(row.total) for row in page.videos}
    assert words == {"Video 1": "Not known", "Video 2": "$2.00"}


def test_new_looks_and_lessons_are_no_work_for_a_video() -> None:
    page = build([talk(), talk(5.0, step="looks"), talk(3.0, step="lessons")])
    assert page.total.value == 9
    assert [row.total.value for row in page.videos] == [1]
    assert [row.name for row in page.steps] == ["New looks", "Lessons", ""]


def test_a_video_is_shown_alone() -> None:
    page = build([talk(), talk(5.0, step="looks"), talk(7.0, video=2)], {"video": "1"})
    assert (page.video, page.total.value, page.videos) == ("Video 1", 1, [])
    assert page.everything == "/usage"


def test_a_model_is_shown_alone() -> None:
    both = talk()
    small = ModelUse("small", 1, 1, 1, 1, 0.25)
    both = replace(both, talk=replace(both.talk, models=(*both.talk.models, small)))
    page = build([both, talk()], {"model": "small"})
    assert (page.total.value, page.total.talks) == (0.25, 1)


def test_strange_choices_become_the_usual_ones() -> None:
    asked = {"period": "1000", "model": "<b>", "video": "x", "series": "none", "show": "all"}
    assert build([talk()], asked).filters == build([talk()]).filters


def test_links_keep_the_other_choices() -> None:
    page = build([talk(), talk(model="small")], {"period": "7", "model": "big"})
    addresses = {choice.name: choice.address for choice in page.filters["period"]}
    assert addresses == {
        "7 days": "/usage?period=7&model=big",
        "30 days": "/usage?model=big",
        "This month": "/usage?period=month&model=big",
        "All": "/usage?period=all&model=big",
    }
    assert "series" not in page.filters  # there is only one


def test_the_change_needs_numbers_from_before() -> None:
    old = talk(2.0, TODAY - timedelta(days=8))
    now = talk(3.0)
    week = {"period": "7"}
    assert build([old, now], week).change == ""  # the app did not count yet on the first days
    first = talk(1.0, TODAY - timedelta(days=40))
    assert build([first, old, now], week).change == "50% more than the 7 days before"
    assert build([first, replace(old, talk=talk(None).talk), now], week).change == ""
    assert build([first, old, now], {"period": "all"}).change == ""


def test_the_month_before_can_be_shorter() -> None:
    month = report.periods(TODAY)["month"]
    before = report.period_before("month", month)
    assert before == report.Period(date(2027, 2, 1), date(2027, 2, 28))
    week = report.periods(TODAY)["7"]
    assert report.period_before("7", week) == report.Period(date(2027, 3, 18), date(2027, 3, 24))


@pytest.mark.parametrize(
    ("days", "kind", "columns"),
    [(0, "day", 1), (30, "day", 31), (31, "week", 6), (400, "month", 14)],
)
def test_the_chart_always_has_room(days: int, kind: str, columns: int) -> None:
    found = report.stretches(TODAY - timedelta(days=days), TODAY)
    assert ({one.kind for one in found}, len(found)) == ({kind}, columns)
    for one, following in zip(found, found[1:], strict=False):
        assert one.last + timedelta(days=1) == following.first
    assert found[0].first <= TODAY - timedelta(days=days) <= TODAY <= found[-1].last


def test_the_columns_add_up() -> None:
    page = build([talk(3.0), talk(1.0, model="small"), talk(2.0, TODAY - timedelta(days=3))])
    assert len(page.columns) == 30
    last = page.columns[-1]
    assert (last.height, page.top) == (100, ["$4", "$2"])
    assert [(part.start, part.size) for part in last.parts] == [(25, 75), (0, 25)]
    assert sum(column.total.value for column in page.columns) == page.total.value


def test_a_model_keeps_its_colour_when_others_are_left_out() -> None:
    talks = [talk(9.0), talk(1.0, model="small")]
    assert build(talks).models[1].colour == 2
    assert build(talks, {"model": "small"}).models[0].colour == 2


def test_the_usual_value_is_from_finished_videos() -> None:
    talks = [talk(value, video=video) for video, value in enumerate([1, 2, 90, 500, None])]
    page = build(talks, finished={0, 1, 2, 4}, seconds=10)
    assert page.usual == "$2.00 from 3 finished"
    per_second = {row.name: row.per_second for row in page.videos}
    assert per_second == {
        "Video 0": "$0.10",
        "Video 1": "$0.20",
        "Video 2": "$9.00",
        "Video 3": "",
        "Video 4": "",
    }


@pytest.mark.parametrize(
    ("name", "words"),
    [
        ("claude-opus-5-6", "Opus 5.6"),
        ("claude-haiku-4-5-20251001", "Haiku 4.5"),
        ("claude-3-7-sonnet", "claude-3-7-sonnet"),
        ("something-else", "something-else"),
        ("", "Not known"),
    ],
)
def test_names_of_models(name: str, words: str) -> None:
    assert usage_page.model_name(name) == words


def test_numbers_in_words() -> None:
    assert [usage_page.short(n) for n in (0, 999, 1000, 999_960, 2.5e9)] == [
        *("0", "999", "1.0K", "1.0M", "2.5B")
    ]
    assert [usage_page.money(n) for n in (0, 0.001, 4.2, 1234.5)] == [
        *("$0.00", "under $0.01", "$4.20", "$1,234")
    ]
    assert [usage_page.length(n) for n in (0, 10, 90, 3600)] == [
        *("0 min", "under 1 min", "2 min", "1 h 00 min")
    ]
    assert usage_page.value_of(Sum()) == "$0.00"


def test_the_page_in_the_dashboard(tmp_path: Path) -> None:
    database = tmp_path / "studio.db"
    with closing(open_database(database)) as connection:
        store = Store(connection)
        app = create_app(database, "testserver", {}, lambda: True)
        with TestClient(app) as web:
            assert "Nothing yet" in web.get("/usage").text
            video = store.create_project("test", "The <b>Bold</b> Story", ["idea"])
            attempt = store.start(video, "idea")
            now = datetime.now(UTC).isoformat()
            use = ModelUse("claude-opus-5-6", 1000, 0, 0, 50, 1.25)
            said = Conversation("ideas", now, 60, 2, "answered", True, (use,))
            store.claude_use(video, "idea", attempt)(said)
            text = web.get("/usage").text
            assert "you did not pay this" in text
            assert "The &lt;b&gt;Bold&lt;/b&gt; Story" in text
            assert "$1.25" in text and "Opus 5.6" in text and "style=" not in text
            assert web.get("/usage?video=99&period=x&show=tokens").status_code == 200
            assert "Claude did nothing" not in text
