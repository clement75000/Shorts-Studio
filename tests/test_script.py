import json
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from library import CONCEPTS, NO_UNIVERSES

from shorts_studio.concepts import Concept, load_concept
from shorts_studio.database import open_database
from shorts_studio.fakes import fake_modules
from shorts_studio.real_steps import real_functions
from shorts_studio.script import find_problems, quotes, word_limits
from shorts_studio.store import NotAllowed, Store
from shorts_studio.worker import Worker

# A narrator alone. The scripts where characters speak are in test_dialogue.py.
CONCEPT = replace(load_concept(CONCEPTS / "last_60_seconds", NO_UNIVERSES), dialogue=False)
LIMITS = word_limits(CONCEPT)
NOTE = "As told in Rome"
PASSAGE = "a common soldier saw his feet and pulled him out"


def claim(text: str, label: str, wording: str = "") -> dict:
    source = {"url": "https://example.org/", "title": "T", "publisher": "P", "kind": "academic"}
    source |= {"verdict": "supports", "passage": PASSAGE, "origin": ""}
    return {"text": text, "label": label, "wording": wording, "note": "", "reason": ""} | {
        "sources": [source],
        "passages_not_found": 0,
    }


CHECKED = {
    "claims": [
        claim("A soldier saw his feet.", "confirmed"),
        claim("He hid behind a curtain.", "disputed", "according to Suetonius"),
        claim("The palace was looted.", "unproven"),
        claim("He was a giant.", "rejected"),
    ],
    "unopened": [],
    "read_on": "2026-12-29",
}
FACTS = {1: CHECKED["claims"][0], 2: CHECKED["claims"][1]}


def line(spoken: str = "", facts=(1,), on_screen: str = "", because: str = "") -> dict:
    texts = {"spoken": spoken, "on_screen": on_screen}
    return texts | {"facts": list(facts), "not_a_fact_because": because}


def script(*lines: dict, count: int = 40) -> dict:
    """These lines, then one filler line that brings the script to the right length."""
    missing = count - sum(len(item["spoken"].split()) for item in lines)
    return {"source_note": NOTE, "lines": [*lines, line("word " * missing)]}


def problems(*lines: dict, count: int = 40, note: str = "") -> str:
    return " ".join(find_problems(script(*lines, count=count)["lines"], FACTS, LIMITS, note))


GOOD = script(
    line("Rome, and a pair of feet."),
    line("He hid behind a curtain.", [2], on_screen="According to Suetonius"),
    line("What would you do?", [], because="It is a question."),
)
CLEAN = {"problems": []}
FINE = {"notes": []}  # the script editor has nothing to say


# --- The rules that the code checks ---


def test_good_script_has_no_problem() -> None:
    assert LIMITS == (30, 88)
    assert find_problems(GOOD["lines"], FACTS, LIMITS) == []


@pytest.mark.parametrize(
    ("bad", "problem"),
    [
        (line("The palace was looted.", [3]), "not in the list: [3]"),
        (line("Something.", []), "does not explain"),
        (line(""), "is empty"),
        (
            line("He hid behind a curtain.", [2]),
            'uses fact "He hid behind a curtain.", so the words "according to Suetonius"',
        ),
        (line("Look.", on_screen="one two three four five six seven eight nine"), "more than 8"),
        (line("He cried “spare me, I beg you”."), 'in no passage: "spare me, I beg you"'),
        (line("He said 'spare me' to them."), 'in no passage: "spare me"'),
    ],
)
def test_broken_rules_are_found(bad, problem) -> None:
    assert f"Line 1 {problem}" in problems(bad) or problem in problems(bad)


def test_length_is_checked() -> None:
    assert "29 spoken words; write 30 to 88" in problems(count=29)
    assert "89 spoken words" in problems(count=89)
    assert "13 lines" in problems(*[line("x")] * 12)
    assert "0 lines" in " ".join(find_problems([], FACTS, LIMITS))


def test_exact_quote_and_spoken_wording_are_accepted() -> None:
    assert problems(line('A soldier “saw his feet”, and "pulled him out".')) == ""
    assert problems(line("According to Suetonius, he hid.", [2])) == ""


def test_source_note_covers_the_whole_video() -> None:
    lines = line("He hides behind a curtain.", [2]), line("He waits behind it.", [2])
    assert "Line 2" in problems(*lines)
    assert problems(*lines, note="According to Suetonius, about AD 121") == ""
    assert "source note has more than 10 words" in problems(note="word " * 11)


def test_extra_texts_on_the_screen_are_rare() -> None:
    assert problems(*[line("x", on_screen="Rome")] * 3) == ""
    assert "More than 3 lines" in problems(*[line("x", on_screen="Rome")] * 4)


def test_apostrophes_are_not_quotes() -> None:
    assert quotes("Claudius's feet. The soldiers' camp. It's over, isn't it?") == []
    assert quotes("They shout 'It's him' and “Hail”.") == ["Hail", "It's him"]


# --- The whole step ---


class Studio:
    def __init__(self, connection, folder: Path):
        self.folder, self.store, self.modules = folder, Store(connection), fake_modules()
        functions = real_functions({CONCEPT.id: CONCEPT})
        self.worker = Worker(self.store, functions, self.modules, folder)
        steps = ["idea", "fact_check", "script"]
        self.video = self.store.create_project(CONCEPT.id, "x", steps, theme="x")
        idea = {"title": "Curtain", "story": "S", "opening": "O", "end_point": "E", "caution": "C"}
        attempt = self.store.start(self.video, "idea")
        self.store.finish(attempt, {"ideas": [idea]})
        self.store.approve(self.video, "idea", attempt, choice=0)
        self.facts = self.store.start(self.video, "fact_check")
        self.store.finish(self.facts, CHECKED)

    def write(self, *answers):
        self.modules.claude.answers = list(answers)
        assert self.worker.run_next()
        assert self.modules.claude.answers == []
        return self.store.attempts(self.video, "script")[-1]

    @property
    def prompts(self) -> list[str]:
        return self.modules.claude.prompts


@pytest.fixture
def studio(tmp_path: Path):
    with closing(open_database(tmp_path / "studio.db")) as connection:
        yield Studio(connection, tmp_path)


def test_script_waits_for_approval_with_its_proof(studio: Studio) -> None:
    done = studio.write(GOOD, CLEAN, FINE)
    assert studio.store.step(studio.video, "script").state == "needs_approval"
    assert [item["id"] for item in done.output["lines"]][:2] == ["line-1", "line-2"]
    assert set(done.output["facts"]) == {"1", "2"}
    assert (done.output["words"], done.output["seconds"]) == (40, 16)
    assert done.output["source_note"] == NOTE
    writing, review, _ = studio.prompts
    assert f'Source note: "{NOTE}"' in review
    assert "{" not in writing
    assert "He hid behind a curtain." in writing
    assert "The palace was looted" not in writing  # unproven
    assert "He was a giant" not in writing  # rejected
    assert "not a fact" in review
    texts = studio.folder / "videos" / "1" / "script" / "1" / "text" / "en.json"
    assert json.loads(texts.read_text(encoding="utf-8"))["line-1"]["spoken"].startswith("Rome")


def test_mistakes_go_back_to_claude(studio: Studio) -> None:
    broken = script(line("The palace was looted.", [3]))
    assert studio.write(broken, GOOD, CLEAN, FINE).state == "done"
    assert "not in the list: [3]" in studio.prompts[1]


def test_hidden_facts_go_back_to_claude_then_to_the_owner(studio: Studio) -> None:
    found = {"problems": [{"line": 3, "problem": "Says that it rained."}]}
    done = studio.write(GOOD, found, GOOD, CLEAN, FINE)
    assert "Line 3: Says that it rained." in studio.prompts[2]
    assert not any(item["warning"] for item in done.output["lines"])

    studio.store.retry(studio.video, "script")
    done = studio.write(GOOD, found, GOOD, found, GOOD, found)
    assert done.output["lines"][2]["warning"] == "Says that it rained."


def test_script_that_keeps_breaking_a_rule_fails(studio: Studio) -> None:
    broken = script(line("The palace was looted.", [3]))
    failed = studio.write(broken, broken, broken)
    assert failed.state == "failed"
    assert "Try again" in failed.error


@pytest.mark.parametrize(
    "answers",
    [
        [None],
        [{}],
        [{"source_note": "", "lines": [{}]}],
        [{"source_note": None, "lines": []}],
        [GOOD, {}],
        [GOOD, None],
    ],
)
def test_incomplete_answers_are_refused(studio: Studio, answers) -> None:
    assert "Try again" in studio.write(*answers).error


def test_refusal_is_passed_with_the_old_script(studio: Studio) -> None:
    first = studio.write(GOOD, CLEAN, FINE)
    studio.store.reject(studio.video, "script", first.id, "More tension")
    studio.store.retry(studio.video, "script")
    studio.write(GOOD, CLEAN, FINE)
    assert "asked for:\nMore tension" in studio.prompts[-3]
    assert "refused this script:\nSource note: " in studio.prompts[-3]


def test_lessons_reach_claude(studio: Studio) -> None:
    studio.store.add_lesson(CONCEPT.id, "script", "Start with a question")
    studio.write(GOOD, CLEAN, FINE)
    assert "- Start with a question" in studio.prompts[0]


def test_fact_checked_by_the_owner_can_be_used(studio: Studio) -> None:
    studio.store.confirm_fact(studio.video, studio.facts, 3, "Smith, page 12")
    done = studio.write(script(line("The palace was looted.", [3])), CLEAN, FINE)
    fact = done.output["facts"]["3"]
    assert (fact["label"], fact["note"]) == ("confirmed", "Checked by you: Smith, page 12")
    assert done.input["facts_confirmed_by_owner"] == {"3": "Smith, page 12"}


def test_rejected_fact_can_never_be_confirmed(studio: Studio) -> None:
    with pytest.raises(NotAllowed, match="Only an unproven fact"):
        studio.store.confirm_fact(studio.video, studio.facts, 4, "I am sure")


# --- The script editor ---

NOTES = {"notes": [{"line": 1, "problem": "It is slow.", "change": "Start with the feet."}]}
BETTER = script(line("A pair of feet."), line("What would you do?", [], because="A question."))
FLAGGED = {"problems": [{"line": 1, "problem": "Nobody says that."}]}


def first_line(done) -> str:
    return done.output["lines"][0]["spoken"]


def test_the_editor_improves_the_story(studio: Studio) -> None:
    done = studio.write(GOOD, CLEAN, NOTES, BETTER, CLEAN)
    assert first_line(done) == "A pair of feet."
    editor, rewrite, review = studio.prompts[2:]
    assert "HOW TO REVIEW A SCRIPT" in editor
    assert "He hid behind a curtain." in editor
    assert "Line 1: It is slow. Start with the feet." in rewrite
    assert "Rome, and a pair of feet." in rewrite
    assert "A pair of feet." in review  # the new version is checked too


@pytest.mark.parametrize(
    "answers",
    [
        [BETTER, FLAGGED, BETTER, FLAGGED],
        [script(line("The palace was looted.", [3]))] * 2,
        [None],
    ],
)
def test_a_better_story_never_replaces_a_proven_one(studio: Studio, answers) -> None:
    done = studio.write(GOOD, CLEAN, NOTES, *answers)
    assert first_line(done) == "Rome, and a pair of feet."
    assert not any(item["warning"] for item in done.output["lines"])


def test_the_notes_stay_when_the_new_version_has_a_mistake(studio: Studio) -> None:
    done = studio.write(GOOD, CLEAN, NOTES, BETTER, FLAGGED, BETTER, CLEAN)
    assert "Start with the feet." in studio.prompts[5]
    assert "Nobody says that." in studio.prompts[5]
    assert first_line(done) == "A pair of feet."


@pytest.mark.parametrize("answer", [None, {}, {"notes": [{"line": "x"}]}])
def test_an_editor_that_cannot_answer_changes_nothing(studio: Studio, answer) -> None:
    assert first_line(studio.write(GOOD, CLEAN, answer)) == "Rome, and a pair of feet."


def test_at_most_three_notes_reach_the_writer(studio: Studio) -> None:
    notes = {"notes": [{"line": 0, "problem": "P.", "change": f"Change {n}."} for n in range(5)]}
    studio.write(GOOD, CLEAN, notes, BETTER, CLEAN)
    assert "Whole script: P. Change 2." in studio.prompts[3]
    assert "Change 3." not in studio.prompts[3]


def test_the_editor_knows_the_owners_wishes_and_lessons(studio: Studio) -> None:
    studio.store.add_lesson(CONCEPT.id, "script", "Start with a question")
    first = studio.write(GOOD, CLEAN, FINE)
    studio.store.reject(studio.video, "script", first.id, "Keep it calm")
    studio.store.retry(studio.video, "script")
    studio.write(GOOD, CLEAN, FINE)
    assert "Keep it calm" in studio.prompts[-1]
    assert "- Start with a question" in studio.prompts[-1]


def test_the_universe_reaches_the_writer_and_the_editor(studio: Studio, monkeypatch) -> None:
    monkeypatch.setattr(Concept, "world", lambda self, work: f"WORLD {work}")
    studio.write(GOOD, CLEAN, FINE)
    writing, _, editor = studio.prompts
    assert "WORLD screenwriting" in writing
    assert "WORLD screenwriting" in editor
