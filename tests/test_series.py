"""The look of a series: used again without new code, with one setting that a video may try."""

import json
from pathlib import Path

import pytest
from test_texts import Claude, browser, design, judged, studio  # noqa: F401 - pytest finds the fixture
from theatre import CONCEPT

from shorts_studio import remotion_engine, series
from shorts_studio.fakes import FakeClaude

CODE = "size = look.captionSize; color = look.ink"


def with_look(size: str = "82") -> dict:
    look = [{"name": "captionSize", "value": size}, {"name": "ink", "value": "#fff"}]
    return design(CODE) | {"look": look}


class Trying(Claude):
    def __init__(self, *answers, name="captionSize", value="94"):
        super().__init__(*answers)
        self.answer = {"name": name, "value": value, "why": "Bigger words are read faster."}

    def ask(self, prompt: str, schema, tools=()):
        assert "captionSize" in schema["properties"]["name"]["enum"]
        self.asked.append(prompt)
        return self.answer


def approve_first(studio) -> None:  # noqa: F811
    made = studio.run(Claude([with_look()], [judged(5)]))
    assert made.output["reusable"]
    assert made.output["trial"] is None
    series.keep(studio.folder, CONCEPT.id, studio.video, made.output)
    studio.new_video()


def look_of(output: dict) -> dict:
    return series.read_look(Path(output["design"]))


def test_the_next_video_uses_the_design_without_new_code(studio) -> None:  # noqa: F811
    approve_first(studio)
    claude = Trying([], [judged(5)], name=series.NONE)
    second = studio.run(claude)
    assert second.error is None
    assert Path(second.output["design"]).read_text(encoding="utf-8") == f"{CODE}\n"
    assert look_of(second.output) == {"captionSize": 82, "ink": "#fff"}
    assert "without new code" in second.output["summary"]


def test_a_video_tries_one_setting_and_the_series_keeps_its_look(studio, browser) -> None:  # noqa: F811
    approve_first(studio)
    second = studio.run(Trying([], [judged(5)]))
    assert second.output["trial"]["before"] == 82
    assert look_of(second.output)["captionSize"] == 94
    studio.run(FakeClaude(), "preview")
    assert browser.get(f"/videos/{studio.video}").text.count("This video tries something") == 2
    series.keep(studio.folder, CONCEPT.id, studio.video, second.output)
    assert series.read_look(series.design_of(studio.folder, CONCEPT.id))["captionSize"] == 82
    assert [bool(one["trial"]) for one in series.videos(studio.folder, CONCEPT.id)] == [False, True]
    assert not series.wants_trial(studio.folder, CONCEPT.id)  # the next one is like the series


def test_a_trial_that_nobody_could_read_is_dropped(studio) -> None:  # noqa: F811
    approve_first(studio)
    studio.texts.mistakes = [["The caption is too wide"]]
    second = studio.run(Trying([], [judged(5)]))
    assert second.output["trial"] is None
    assert look_of(second.output)["captionSize"] == 82


def test_claude_adapts_a_design_that_does_not_fit(studio) -> None:  # noqa: F811
    approve_first(studio)
    studio.texts.mistakes = [["The word is too long"]]
    claude = Trying([with_look("70")], [judged(5)], name=series.NONE)
    second = studio.run(claude)
    assert look_of(second.output)["captionSize"] == 70
    assert "THE DESIGN OF THE LAST APPROVED VIDEO" in claude.asked[-1]


def test_a_design_for_one_video_only_is_an_example(studio) -> None:  # noqa: F811
    bad = ["The caption is too wide"]
    studio.texts.mistakes = [[], bad, [], bad, [], bad]  # only with the texts of another video
    claude = Claude([with_look()] * 3, [judged(5)])
    made = studio.run(claude)
    assert made.output["design"]
    assert not made.output["reusable"]
    assert "With the texts of another video" in claude.asked[1]
    series.keep(studio.folder, CONCEPT.id, studio.video, made.output)
    assert not series.is_ready(studio.folder, CONCEPT.id)


@pytest.mark.parametrize(
    ("code", "look", "problem"),
    [
        ("look.size", {}, "has no size"),
        ("1", {"size": 3}, "never reads look.size"),
        ("look.ink", {"ink": "url(x)"}, "not a color"),
        ("look.ink", {"ink": "#fff; }"}, "not a color"),
    ],
)
def test_the_code_and_its_settings_must_agree(code: str, look: dict, problem: str) -> None:
    assert problem in " ".join(series.find_problems(code, look))


def test_settings_become_numbers_or_words() -> None:
    values = [
        series.value_of(text) for text in ("82", " 0.5 ", "-3", "#ffffff", "rgba(1, 2, 3, 0.5)")
    ]
    assert values == [82, 0.5, -3, "#ffffff", "rgba(1, 2, 3, 0.5)"]
    assert not series.find_problems("look.a look.b", {"a": values[4], "b": values[3]})


def test_another_setting_gives_other_pictures(tmp_path: Path) -> None:
    path = tmp_path / series.DESIGN
    series.write(path, CODE, {"captionSize": 82})
    first = remotion_engine._key(path, {}, 100)
    series.settings_of(path).write_text(json.dumps({"captionSize": 94}), encoding="utf-8")
    assert remotion_engine._key(path, {}, 100) != first


def test_the_other_video_is_hard() -> None:
    texts = series.other_video(CONCEPT)
    assert {caption["speaker"] for caption in texts["captions"]} == {0, 1, 2}
    assert texts["note"] == ""
    assert texts["graphics"][0]["to"] <= texts["frames"]
    assert texts["graphics"][0]["from"] >= texts["extras"][0]["to"]
