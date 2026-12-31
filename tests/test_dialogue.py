"""Characters who speak, from the script to the captions."""

import json
from contextlib import closing
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from library import CONCEPTS, NO_UNIVERSES
from starlette.testclient import TestClient
from test_script import CHECKED, CLEAN, FACTS, FINE, PASSAGE, line
from test_shots import LENGTH, LINES, PLAN

from shorts_studio import art_direction, casting, dialogue, facts, script, shots
from shorts_studio.concepts import load_concept
from shorts_studio.dashboard.app import create_app
from shorts_studio.database import open_database
from shorts_studio.demo import FUNCTIONS, add_demo_video, demo_modules
from shorts_studio.details import _notices
from shorts_studio.fakes import FakeClaude, FakeVoice
from shorts_studio.narration import NarrationError, narrate
from shorts_studio.paths import ROOT
from shorts_studio.settings import ConceptError
from shorts_studio.store import Store
from shorts_studio.video import write_texts
from shorts_studio.worker import Worker

HISTORY = replace(load_concept(CONCEPTS / "last_60_seconds", NO_UNIVERSES), dialogue=True)
STORY = replace(load_concept(CONCEPTS / "tiny_stories", NO_UNIVERSES), dialogue=True)
FOX = {"id": "fox", "name": "Fox", "who": "An old, slow fox"}
QUOTE = "a common soldier saw his feet"  # words of the pretend page
IDEA = {"title": "T", "story": "S", "opening": "O", "end_point": "E", "caution": ""}


def says(who: str, item: dict) -> dict:
    return {"speaker": who} | item


def draft(*lines: dict, characters=(FOX,), words: int = 20) -> dict:
    missing = words - sum(len(item["spoken"].split()) for item in lines)
    filler = says("narrator", line("word " * missing, [], because="It is only a word."))
    return {"source_note": "", "characters": list(characters), "lines": [*lines, filler]}


def make_job(folder: Path, *answers, **results):
    return SimpleNamespace(
        results={"idea": {"ideas": [IDEA]}, "fact_check": CHECKED, **results},
        choices={"idea": 0},
        project=SimpleNamespace(language="en", theme="", id=1),
        folder=folder,
        feedback=None,
        history=[],
        lessons=[],
        confirmed_by_owner={},
        modules=SimpleNamespace(voice=FakeVoice(), claude=FakeClaude(answers)),
    )


# --- The settings ---


def test_dialogue_is_a_setting_of_the_concept(tmp_path):
    source = CONCEPTS / "tiny_stories"
    for item in ("prompts", "kit", "art_direction"):
        (tmp_path / "x" / item).mkdir(parents=True, exist_ok=True)
        for file in (source / item).glob("*.*"):
            (tmp_path / "x" / item / file.name).write_bytes(file.read_bytes())
    for name in ("scoring.toml", "kit.toml", "concept.toml"):
        (tmp_path / "x" / name).write_bytes((source / name).read_bytes())
    text = (source / "concept.toml").read_text(encoding="utf-8")
    text = "\n".join(x for x in text.splitlines() if not x.startswith("dialogue"))
    concept = tmp_path / "x" / "concept.toml"
    concept.write_text(text, encoding="utf-8")
    assert load_concept(tmp_path / "x", NO_UNIVERSES).dialogue is False
    concept.write_text(f"dialogue = true\n{text}", encoding="utf-8")
    assert load_concept(tmp_path / "x", NO_UNIVERSES).dialogue is True
    concept.write_text(f"dialogue = true\n{text}".replace('  "voice",\n', ""), encoding="utf-8")
    with pytest.raises(ConceptError, match="needs the voice step"):
        load_concept(tmp_path / "x", NO_UNIVERSES)


def test_characters_speak_in_both_concepts():
    assert all(
        load_concept(CONCEPTS / x, NO_UNIVERSES).dialogue
        for x in ("last_60_seconds", "tiny_stories")
    )


def test_a_character_of_the_universe_keeps_its_voice():
    """Its id is the name of its file, and the script must use the same one."""
    world = SimpleNamespace(folder=ROOT / "universes" / "tiny-stories")
    assert casting._recurring(SimpleNamespace(universe=world)) == {"narrator", "dib"}
    assert "keeps the id" in script._rules(STORY) and "keeps the id" in script._rules(HISTORY)


def test_exact_words_are_searched_only_for_dialogue(tmp_path):
    seen = {}
    for concept in (HISTORY, replace(HISTORY, dialogue=False)):
        claude = FakeClaude([RuntimeError("enough")])
        job = make_job(tmp_path)
        job.modules.claude = claude
        with pytest.raises(RuntimeError):
            facts._research(job, concept, IDEA, tmp_path / "saved")
        seen[concept.dialogue] = claude.prompts[0]
    assert "exact words in quotation marks" in seen[True]
    assert "Do not write quotations" not in seen[True]
    assert "Do not write quotations" in seen[False]


# --- The script ---


def test_an_invented_character_speaks(tmp_path):
    talk = says("fox", line("Is it raining yet?", [], because="It is invented."))
    job = make_job(tmp_path, draft(talk), CLEAN, FINE)
    result = script.write_script(job, STORY)
    assert result["characters"] == [FOX]
    assert dialogue.speakers(result) == {"line-1": "fox"}
    assert dialogue.spoken_text(result).startswith("Fox: Is it raining yet?\nword")
    writing, review, editor = job.modules.claude.prompts
    assert "WHO SPEAKS" in writing and "The narrator tells what someone says" not in writing
    assert "spoken by fox" in review and "Character fox: Fox. An old, slow fox" in editor


def test_without_the_setting_nothing_changes(tmp_path):
    plain = {"source_note": "", "lines": [line("word " * 20, [], because="Nothing.")]}
    job = make_job(tmp_path, plain, CLEAN, FINE)
    result = script.write_script(job, replace(STORY, dialogue=False))
    assert "speaker" not in result["lines"][0]
    assert "WHO SPEAKS" not in job.modules.claude.prompts[0]
    assert "The narrator tells what someone says" in job.modules.claude.prompts[0]


def test_a_real_person_only_says_words_of_a_page(tmp_path):
    soldier = {"id": "soldier", "name": "A soldier", "who": "A guard of 30"}
    invented = says("soldier", line("I found him hiding here!"))
    copied = says("soldier", line(QUOTE.capitalize() + "!"))
    answers = [draft(x, characters=[soldier], words=40) for x in (invented, copied)]
    for answer in answers:
        answer["lines"][-1] |= {"facts": [1], "not_a_fact_because": ""}
    job = make_job(tmp_path, *answers, CLEAN, FINE)
    result = script.write_script(job, HISTORY)
    assert result["lines"][0]["spoken"].startswith("A common soldier")
    assert "makes soldier say words that are in no passage" in job.modules.claude.prompts[1]
    assert "this very person spoke these words" in job.modules.claude.prompts[2]
    assert "copied from a source, and are fixed" in job.modules.claude.prompts[3]


def test_words_need_a_fact_and_a_passage_that_supports_them():
    said = says("soldier", line(QUOTE))
    assert script.quote_problems([said], FACTS) == []
    assert script.quote_problems([said | {"facts": []}], FACTS)
    against = deepcopy(FACTS)
    against[1]["sources"][0]["verdict"] = "contradicts"
    assert script.quote_problems([said], against)
    assert PASSAGE.startswith(QUOTE)


@pytest.mark.parametrize(
    ("characters", "speaker", "problem"),
    [
        ([FOX], "narrator", "never speaks"),
        ([], "fox", 'is not in "characters"'),
        ([FOX, FOX], "fox", "same id"),
        ([FOX | {"id": "Old Fox"}], "Old Fox", "small letters"),
        ([FOX | {"id": "center"}], "center", "already means something else"),
        ([FOX | {"who": ""}], "fox", "does not say who"),
        ([FOX, FOX | {"id": "a"}, FOX | {"id": "b"}], "fox", "at most 2"),
    ],
)
def test_mistakes_about_characters_are_found(characters, speaker, problem):
    lines = [says(speaker, line("Hello."))]
    assert problem in " ".join(dialogue.character_problems(characters, lines, {"center"}))


# --- The voice ---


def test_a_voice_for_a_narrator_alone_refuses_characters(tmp_path):
    lines = [{"id": "line-1", "spoken": "Hello.", "speaker": "fox"}]
    job = make_job(tmp_path, script={"lines": lines, "characters": [FOX]})
    with pytest.raises(NarrationError, match="voice use ttsforfree"):
        narrate(job, STORY, tmp_path)


# --- The shots ---

SAID_BY = {"line-2": "claudius"}


def test_who_speaks_must_be_seen():
    kit = shots_kit()
    assert shots.find_problems(PLAN, kit, LINES, LENGTH, SAID_BY) == []
    hidden = deepcopy(PLAN)
    del hidden["shots"][1]["cast"][0]
    found = " ".join(shots.find_problems(hidden, kit, LINES, LENGTH, SAID_BY))
    assert "claudius says line-2, but no shot shows claudius" in found


def shots_kit():
    from theatre import CONCEPT

    return CONCEPT.kit


def whole_plan() -> dict:
    plan = deepcopy(PLAN) | {"setting": None}
    for shot in plan["shots"]:
        shot |= {"why": "", "set": ""}
    return plan


def test_each_shot_knows_who_talks_and_when():
    result = shots._result(whole_plan(), LINES, LENGTH, SAID_BY)
    talk = result["shots"][1]["speech"]
    assert [item["who"] for item in talk] == ["claudius"]
    start = result["shots"][1]["start"]
    assert talk[0]["from"] + start == pytest.approx(3.1, abs=0.02)
    assert talk[0]["to"] + start == pytest.approx(6.2, abs=0.02)
    assert [("speech" in shot) for shot in result["shots"]] == [False, True, False, False, False]


def test_only_a_plan_with_speech_changes_the_3d_work():
    silent = shots._result(whole_plan(), LINES, LENGTH, {})
    talking = shots._result(whole_plan(), LINES, LENGTH, SAID_BY)
    assert all("speech" not in shot for shot in silent["shots"])
    assert dialogue.for_artist(silent) == dialogue.for_director(silent) == []
    assert "mouth" in dialogue.for_artist(talking)[0]
    assert "- shot-02: claudius talks from 0.1 to 3.2 s" in dialogue.for_director(talking)


def test_the_art_director_knows_who_talks(tmp_path):
    talking = shots._result(whole_plan(), LINES, LENGTH, SAID_BY)
    pictures = {shot["name"]: [] for shot in talking["shots"]}
    job = make_job(tmp_path, shot_list=talking)
    prompt = art_direction._prompt(job, HISTORY, pictures, tmp_path, [])
    assert "claudius talks from" in prompt


# --- The video and its description ---


def test_the_captions_of_a_character_have_their_own_color(tmp_path):
    words = [
        {"line": "line-1", "text": "Look", "start": 0, "end": 1},
        {"line": "line-2", "text": "Rain!", "start": 1, "end": 2},
    ]
    lines = [
        {"id": "line-1", "start": 0, "end": 1, "speaker": "narrator"},
        {"id": "line-2", "start": 1, "end": 2, "speaker": "fox"},
    ]
    write_texts(tmp_path / "new.ass", words, lines, 3)
    one, two = (tmp_path / "new.ass").read_text(encoding="utf-8").splitlines()[-2:]
    assert "FFD9A0" not in one and two.count("FFD9A0") == 2
    old = [{name: x[name] for name in ("id", "start", "end")} for x in lines]
    write_texts(tmp_path / "old.ass", words, old, 3)
    assert "FFD9A0" not in (tmp_path / "old.ass").read_text(encoding="utf-8")


def test_the_description_names_the_synthetic_voices(tmp_path):
    said = [{"id": "line-1", "spoken": "Hello.", "speaker": "fox"}]
    for lines, words in ((said, "the characters have"), ([], "The narration uses")):
        found = {"voice": {}, "script": {"lines": lines}, "shot_list": {"cast": []}}
        assert words in _notices(make_job(tmp_path, **found), STORY)[0]


# --- The pages ---


def test_the_pages_show_who_speaks(tmp_path):
    with closing(open_database(tmp_path / "studio.db")) as connection:
        store = Store(connection)
        video = add_demo_video(store)
        worker = Worker(store, FUNCTIONS, demo_modules(), tmp_path)
        for step in ("universe", "idea", "script"):
            while worker.run_next():
                pass
            choice = {"choice": 0} if step == "idea" else {}
            store.approve(video, step, store.attempts(video, step)[-1].id, **choice)
        while worker.run_next():
            pass
        voice = store.attempts(video, "voice")[-1]
        assert voice.state == "done", voice.error
        assert [person["voice"] for person in voice.output["cast"]] == ["Ann", "Dan"]
        json.dumps(voice.output)
    address = "127.0.0.1:8420"
    app = create_app(tmp_path / "studio.db", address, {}, lambda: True)
    with TestClient(app, base_url=f"http://{address}") as browser:
        page = browser.get(f"/videos/{video}").text
    assert "<strong>Nobody</strong>: Dan, male. Another pretend reason." in page
    assert "<strong>Nobody:</strong>" in page
    assert "Credits left on the account after this: 1,000." in page
