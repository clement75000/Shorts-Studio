from contextlib import closing
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from library import CONCEPTS, NO_UNIVERSES
from theatre import CONCEPT, THEATRE

from shorts_studio import skill_log
from shorts_studio.concepts import Concept, load_concept
from shorts_studio.database import open_database
from shorts_studio.fakes import fake_modules
from shorts_studio.kit import load_kit
from shorts_studio.lessons import request
from shorts_studio.real_steps import real_functions
from shorts_studio.render import fits
from shorts_studio.settings import ConceptError
from shorts_studio.shots import cut_frames, find_problems, words_by_line
from shorts_studio.store import Store
from shorts_studio.worker import Worker

KIT = CONCEPT.kit
SPOKEN = [  # a real narration, with the times of its lines
    (0.1, 2.8, "Two feet are sticking out from under a palace curtain."),
    (3.1, 6.2, "The man behind it is hiding, and he is terrified."),
    (6.6, 9.9, "Caligula, emperor of Rome, has just been murdered."),
    (10.3, 14.0, "His name is Claudius. He is the dead emperor's uncle."),
]
VOICE_SECONDS = 14.3
LENGTH = 15.3


def words() -> list[dict]:
    timed = []
    for number, (start, end, text) in enumerate(SPOKEN, 1):
        each = (end - start) / len(text.split())
        for i, word in enumerate(text.split()):
            times = {"start": round(start + i * each, 3), "end": round(start + (i + 1) * each, 3)}
            timed.append({"line": f"line-{number}", "text": word} | times)
    return timed


LINES = words_by_line(words())


def member(id: str, spot: str, action: str, faces: str = "camera", goes_to: str = "") -> dict:
    return {"id": id, "spot": spot, "action": action, "faces": faces, "goes_to": goes_to}


def shot(line: int, word: int, framing: str, target: str, *cast: dict, **changes) -> dict:
    camera = {"framing": framing, "height": "eye", "move": "still", "target": target}
    view = {"what": "Something.", "place": "room", "light": "daylight", "camera": camera}
    return {"line": f"line-{line}", "word": word, "cast": list(cast)} | view | changes


CURTAIN = member("curtain", "rail", "sway")
CLAUDIUS = member("claudius", "behind", "hide", "curtain")
PLAN = {
    "cast": [
        {"id": "claudius", "model": "man", "who": "Claudius"},
        {"id": "curtain", "model": "curtain", "who": "The curtain"},
        {"id": "wreath", "model": "wreath", "who": "Caligula's wreath"},
    ],
    "shots": [
        shot(1, 1, "detail", "claudius", CLAUDIUS, CURTAIN),
        shot(2, 1, "medium", "curtain", CLAUDIUS, CURTAIN),
        shot(3, 1, "detail", "wreath", member("wreath", "center", "lie"), CURTAIN),
        shot(4, 1, "close", "claudius", CLAUDIUS, CURTAIN),
        shot(4, 5, "wide", "claudius", CLAUDIUS, CURTAIN),
    ],
    "missing": [],
    "sets": [],
}


def changed(change) -> dict:
    plan = deepcopy(PLAN)
    change(plan)
    return plan


def problems(plan: dict) -> str:
    return " ".join(find_problems(plan, KIT, LINES, LENGTH))


# --- Lengths ---


def test_cuts_fall_in_the_silence_and_add_up_to_the_whole_video():
    starts = [(x["line"], x["word"]) for x in PLAN["shots"]]
    cuts = cut_frames(starts, LINES, LENGTH)
    assert cuts[0] == 0
    assert cuts[1] == round((2.8 + 3.1) / 2 * 24)
    assert cuts[-1] == round(LENGTH * 24)
    assert cuts == sorted(cuts)


# --- The rules ---


def test_a_good_plan_has_no_problem():
    assert problems(PLAN) == ""


def set_shot(number: int, **values):
    return lambda plan: plan["shots"][number].update(values)


def set_camera(number: int, **values):
    return lambda plan: plan["shots"][number]["camera"].update(values)


def set_member(**values):
    return lambda plan: plan["shots"][0]["cast"][0].update(values)


def add_neighbour(plan):
    plan["cast"].append({"id": "guard", "model": "guard", "who": "A guard"})
    guard = member("guard", "center", "walk", "camera", "rail")
    plan["shots"][0]["cast"].append(guard)


def set_cast(**values):
    return lambda plan: plan["cast"][0].update(values)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (set_shot(0, word=2), "Shot 1 must start at the first word"),
        (set_shot(1, word=99), "a word that does not exist"),
        (set_shot(1, line="line-9"), "a word that does not exist"),
        (set_shot(2, line="line-1", word=3), "do not follow the order"),
        (set_shot(4, word=2), "Shot 4 lasts 0.6 seconds"),
        (lambda plan: plan["shots"].pop(1), "Shot 1 lasts 6.4 seconds"),
        (lambda plan: plan["shots"].clear(), "There are 0 shots"),
        (set_shot(0, what=""), "does not say what"),
        (set_shot(0, place="moon"), 'does not have: "moon"'),
        (set_shot(0, light="laser"), 'does not have: "laser"'),
        (set_camera(0, framing="huge"), "unknown camera framing"),
        (set_camera(0, target="wreath"), 'points the camera at "wreath"'),
        (set_camera(1, framing="detail", target="claudius"), "Shot 2 shows the same view"),
        (set_member(id="nobody"), "is not in the cast"),
        (set_member(action="kneel"), "which its model cannot do"),
        (set_member(spot="far"), "which this place does not have"),
        (set_member(goes_to="far"), "which this place does not have"),
        (set_member(spot="rail"), "at the same spot"),
        (
            add_neighbour,
            "people at rail and behind, which are too",
        ),
        (set_member(faces="claudius"), 'face "claudius", which is not there'),
        (lambda plan: plan["shots"][0]["cast"][1].update(spot="center"), "only be at rail"),
        (lambda plan: plan["shots"][0]["cast"].append(CURTAIN), "same member of the cast twice"),
        (lambda plan: plan["shots"][3]["cast"].pop(), "Shot 4 is in room, so curtain must"),
        (set_cast(id="Claudius I"), "may only have small letters"),
        (set_cast(id="center"), "already the name"),
        (set_cast(id="curtain"), "is given twice"),
        (set_cast(model="dragon"), 'no model "dragon"'),
    ],
)
def test_broken_rules_are_found(change, problem):
    assert problem in problems(changed(change))


# --- The kit ---


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        ('only_at = ["rail"]', 'only_at = ["roof"]', "no place has: roof"),
        ('lie = "Lies on the floor"', '"Lie Down" = "x"', "use only small letters"),
        ('daylight = "', 'daylight = ""\nother = "', "daylight is empty"),
        ('"behind"]]', '"roof"]]', "too_close needs pairs"),
        ("[models.wreath.actions]", "[models.wreath.moves]", "actions is missing"),
        ('description = "A small lamp', 'size = 1\ndescription = "A small lamp', "size"),
    ],
)
def test_mistakes_in_the_kit_are_explained(tmp_path, old, new, problem):
    text = THEATRE.read_text(encoding="utf-8")
    assert old in text
    (tmp_path / "kit.toml").write_text(text.replace(old, new, 1), encoding="utf-8")
    with pytest.raises(ConceptError, match=problem):
        load_kit(tmp_path / "kit.toml", tmp_path)


# --- The whole step ---


@pytest.fixture
def run(tmp_path: Path):
    with closing(open_database(tmp_path / "studio.db")) as connection:
        store = Store(connection)
        modules = fake_modules()
        worker = Worker(store, real_functions({CONCEPT.id: CONCEPT}), modules, tmp_path)
        video = store.create_project(CONCEPT.id, "x", ["idea", "script", "voice", "shot_list"])
        idea = {"title": "Curtain", "story": "S", "opening": "O", "end_point": "E", "caution": "C"}
        fact = {"text": "He hid behind a curtain."}
        for step, output in (
            ("idea", {"ideas": [idea]}),
            ("script", {"lines": [], "facts": {"1": fact}}),
            ("voice", {"words": words(), "seconds": VOICE_SECONDS}),
        ):
            attempt = store.start(video, step)
            store.finish(attempt, output)
            if step != "voice":
                store.approve(video, step, attempt, choice=0 if step == "idea" else None)

        def go(*answers):
            modules.claude.answers.extend(answers)
            assert worker.run_next()
            return store.attempts(video, "shot_list")[-1]

        go.claude, go.store = modules.claude, store
        yield go


def test_the_step_gives_each_shot_its_length_and_its_words(run):
    result = run(PLAN).output
    assert [x["name"] for x in result["shots"]][:2] == ["shot-01", "shot-02"]
    assert result["shots"][3]["said"] == "His name is Claudius."
    assert result["shots"][4]["said"] == "He is the dead emperor's uncle."
    assert sum(x["frames"] for x in result["shots"]) == result["frames"] == round(LENGTH * 24)
    assert result["shots"][0]["seconds"] + result["shots"][1]["seconds"] == pytest.approx(
        result["shots"][2]["start"], abs=0.002
    )


def test_a_cast_member_that_is_never_seen_is_left_out(run):
    plan = changed(lambda x: x["cast"].append({"id": "ghost", "model": "man", "who": "G"}))
    assert "ghost" not in [x["id"] for x in run(plan).output["cast"]]


def test_claude_knows_how_to_plan_camera_and_cuts(run):
    run(PLAN)
    prompt = run.claude.prompts[0]
    assert "# Page cinematography" in prompt
    assert "# Page video-editing" in prompt
    assert prompt.index("Rules:") < prompt.index("HOW TO PLAN CAMERA AND CUTS")
    assert "HOW PICTURES TELL A STORY" in prompt


def test_lessons_reach_claude(run):
    run.store.add_lesson(CONCEPT.id, "shot_list", "Show faces when someone is afraid")
    run(PLAN)
    assert "- Show faces when someone is afraid" in run.claude.prompts[0]


def test_mistakes_go_back_to_claude(run):
    bad = changed(set_shot(0, place="moon"))
    assert run(bad, PLAN).state == "done"
    first, second, _ = run.claude.prompts
    assert "He hid behind a curtain." in first
    assert "Model guard" in first
    assert "line-3, 6.6 to 9.9 s: 1:Caligula,(6.6)" in first
    assert 'does not have: "moon"' in second


def test_after_three_bad_plans_the_step_fails(run):
    attempt = run(*[changed(set_shot(0, place="moon"))] * 3)
    assert attempt.state == "failed"
    assert "Try again" in attempt.error


def test_an_incomplete_answer_is_explained(run):
    assert "incomplete" in run({"cast": [], "shots": [{}], "missing": []}).error


NOTES = {"notes": [{"shot": 2, "problem": "Nobody moves.", "change": "Let him turn his head."}]}


def test_the_art_director_corrects_the_plan_before_any_3d_work(run, tmp_path):
    better = changed(set_shot(1, what="He turns his head."))
    done = run(PLAN, NOTES, better)
    assert done.output["shots"][1]["what"] == "He turns his head."
    planner, director, again = run.claude.prompts
    assert "# Scorecard" in director and "# Page cinematography" in director
    assert "THE 3D ARTIST" in planner
    for once in ("# Page cinematography", "# Page visual-storytelling", "THE LOOK\n"):
        assert director.count(once) == 1  # the brief of the planner already has them
    assert "Shot 2: Nobody moves. Let him turn his head." in again
    log = skill_log.read(tmp_path / "videos/1/shot_list/1")
    assert [entry["task"] for entry in log] == ["shots", "plan_review", "shots"]
    assert log[1]["delivered"].startswith("Asked for 1 change: Shot 2")


@pytest.mark.parametrize("answers", [[{"notes": []}], [{"notes": 3}], [NOTES, {}]])
def test_a_plan_that_works_is_kept(run, answers):
    done = run(PLAN, *answers)
    assert done.error is None
    assert done.output["shots"][1]["what"] == "Something."


def test_the_owners_request_reaches_the_planner(run):
    run(PLAN)
    assert "WHAT THE OWNER ASKED FOR" not in run.claude.prompts[0]  # this video has no theme
    project = SimpleNamespace(theme="Caesar, in 2 shots")
    assert "Caesar, in 2 shots" in request(SimpleNamespace(project=project))


def test_the_universe_reaches_claude(run, monkeypatch) -> None:
    monkeypatch.setattr(Concept, "world", lambda self, work: f"WORLD {work}")
    run(PLAN)
    assert "WORLD motion" in run.claude.prompts[0]


# --- A neutral kit shows nothing of the story ---

ROOF = {"id": "roof", "what": "A flat roof in London in 1923, with a low stone edge"}
LONDON = {"country": "GB", "town": "London", "first_year": 1923, "last_year": 1923}


def on_the_roof(**changes) -> dict:
    cast = [member("dryland", "center", "work")]
    view = {"what": "He works.", "set": "roof", "place": "open_ground", "light": "night"}
    camera = {"framing": "medium", "height": "eye", "move": "still", "target": "dryland"}
    lines = [
        {"line": f"line-{n}", "word": 1, "cast": cast, "camera": camera} | view for n in (1, 2)
    ]
    lines[1] = lines[1] | {"camera": camera | {"framing": "close"}} | changes
    who = {"id": "dryland", "model": "man", "who": "A BBC engineer in a wool coat"}
    return {"cast": [who], "shots": lines, "missing": [], "sets": [ROOF], "setting": LONDON}


NEUTRAL_KIT = load_concept(CONCEPTS / "last_60_seconds", NO_UNIVERSES).kit


@pytest.mark.parametrize(
    ("plan", "problem"),
    [
        (on_the_roof(set="tower"), 'happens in "tower", which is not in "sets"'),
        (on_the_roof(place="empty_room"), 'puts the set "roof" in another place'),
        (on_the_roof() | {"sets": [ROOF | {"what": ""}]}, 'does not say what "roof" is'),
        (on_the_roof() | {"setting": None}, '"setting" is missing'),
        (on_the_roof() | {"setting": LONDON | {"country": "England"}}, "two capital letters"),
        (on_the_roof() | {"setting": LONDON | {"country": ""}}, "it must have a country"),
        (on_the_roof() | {"setting": LONDON | {"first_year": 1800}}, "at most 100 years"),
        (on_the_roof() | {"setting": LONDON | {"last_year": 1900}}, "from the first to the last"),
    ],
)
def test_the_real_places_must_be_described(plan, problem) -> None:
    lines = {"line-1": LINES["line-1"], "line-2": LINES["line-2"]}
    assert find_problems(on_the_roof(), NEUTRAL_KIT, lines, 6.5) == []
    assert problem in " ".join(find_problems(plan, NEUTRAL_KIT, lines, 6.5))


def test_shots_planned_with_an_older_kit_are_not_drawn() -> None:
    assert fits(on_the_roof(), NEUTRAL_KIT)
    assert not fits(PLAN, NEUTRAL_KIT)
    assert fits(PLAN, KIT)
