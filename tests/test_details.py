"""The title, the description and the final approval. Claude is always fake."""

import json
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from library import NO_UNIVERSES
from starlette.testclient import TestClient
from theatre import CONCEPT

from shorts_studio.concepts import load_concept
from shorts_studio.dashboard.app import create_app
from shorts_studio.database import open_database
from shorts_studio.details import find_problems
from shorts_studio.fakes import fake_modules
from shorts_studio.kit import load_kit
from shorts_studio.paths import KITS, ROOT
from shorts_studio.real_steps import real_functions
from shorts_studio.store import Store
from shorts_studio.worker import Worker

MARBLES = load_concept(Path(__file__).parent / "concepts" / "marble_race", NO_UNIVERSES)
VOICE = "The narration uses a synthetic voice."
PASSAGE = "a common soldier saw his feet and pulled him out"
CREDIT = "by Some Author"
CONCEPT_CREDITS = CONCEPT.kit.models["guard"].credits.values()
CLEAN = {"problems": []}
SPEECH = {"seconds": 1.0, "voice": "Ava", "service": "azure", "lines": [], "words": []}
SHOTS = {"seconds": 1.0, "frames": 24, "shots": [], "missing": []}


def fact(text: str, wording: str = "", page: str = "one") -> dict:
    source = {"url": f"https://example.org/{page}", "title": f"Page <{page}>", "publisher": "P"}
    source |= {"kind": "academic", "passage": PASSAGE, "origin": ""}
    against = source | {"verdict": "contradicts", "url": "https://example.org/against"}
    return {"text": text, "label": "confirmed", "wording": wording, "note": "", "reason": ""} | {
        "sources": [source | {"verdict": "supports"}, against]
    }


FACTS = {
    1: fact("A soldier saw his feet."),
    2: fact("He hid behind a curtain.", "according to Suetonius", "two"),
}


def text(words: str, facts=(1,), because: str = "") -> dict:
    return {"text": words, "facts": list(facts), "not_a_fact_because": because}


GOOD = {
    "title": text("The Feet That Changed Rome"),
    "description": [text("A soldier saw his feet."), text("He hid behind a curtain.", [2])],
    "hashtags": ["Rome", "#history"],
}


class Studio:
    def __init__(self, connection, folder: Path):
        self.folder, self.store, self.modules = folder, Store(connection), fake_modules()
        self.concepts = {concept.id: concept for concept in (CONCEPT, MARBLES)}

    def run(self) -> None:
        functions = real_functions(self.concepts)
        wanted = {step: functions[step] for step in ("details", "final_approval")}
        Worker(self.store, wanted, self.modules, self.folder).run_next()

    def video(self, model: str = "guard") -> int:
        idea = {"title": "Curtain", "story": "S", "opening": "O", "end_point": "E"}
        line = {"id": "line-1", "spoken": "Two feet.", "on_screen": "", "facts": [1]}
        script = {"lines": [line], "source_note": "According to Suetonius"}
        script["facts"] = {str(number): item for number, item in FACTS.items()}
        return self.prepare(CONCEPT.id, model, idea, script=script, voice=SPEECH)

    def prepare(self, concept: str, model: str, idea: dict, **more) -> int:
        finished = self.folder / "video.mp4"
        finished.write_bytes(b"video")
        results = {
            "idea": {"ideas": [idea]},
            **more,
            "shot_list": SHOTS | {"cast": [{"id": "x", "model": model, "who": "W"}]},
            "edit": {"video": str(finished)},
        }
        steps = [*results, "details", "final_approval", "publish"]
        video = self.store.create_project(concept, "Curtain", steps)
        for step, output in results.items():
            attempt = self.store.start(video, step)
            self.store.finish(attempt, output)
            if step in ("idea", "script"):
                self.store.approve(video, step, attempt, choice=0 if step == "idea" else None)
        return video

    def write(self, video: int, *answers):
        self.modules.claude.answers = list(answers)
        self.run()
        return self.store.attempts(video, "details")[-1]

    def last(self, video: int, step: str = "final_approval"):
        return self.store.attempts(video, step)[-1]


@pytest.fixture
def studio(tmp_path: Path) -> Iterator[Studio]:
    with closing(open_database(tmp_path / "studio.db")) as connection:
        yield Studio(connection, tmp_path)


def problems(answer: dict, note: str = "According to Suetonius") -> str:
    tags = [tag.lstrip("#") for tag in answer["hashtags"]]
    return " ".join(find_problems(answer["title"], answer["description"], tags, FACTS, note))


# --- What Claude writes ---


def test_good_details_have_no_problem() -> None:
    assert problems(GOOD) == ""


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"title": text("x" * 61)}, "61 characters"),
        ({"title": text("The palace was looted", [3])}, "not in the list: [3]"),
        ({"title": text("Rome <burns>")}, "< or > sign"),
        ({"description": []}, "1 to 5 sentences"),
        ({"description": [text("Something.", [])]}, "does not explain"),
        ({"description": [text("He said “spare me”.")]}, 'in no passage: "spare me"'),
        ({"hashtags": ["Rome"]}, "2 to 5 different hashtags"),
        ({"hashtags": ["Rome", "Rome"]}, "2 to 5 different hashtags"),
        ({"hashtags": ["Rome", "two words"]}, "one word of letters"),
    ],
)
def test_broken_rules_are_found(change, problem) -> None:
    assert problem in problems(GOOD | change)


def test_required_words_must_be_somewhere() -> None:
    assert 'the words "according to Suetonius"' in problems(GOOD, note="")
    told = [*GOOD["description"], text("This is told according to Suetonius.", [2])]
    assert problems(GOOD | {"description": told}, note="") == ""


def test_mistakes_go_back_to_claude(studio: Studio) -> None:
    done = studio.write(
        studio.video(),
        GOOD | {"title": text("x" * 61)},
        GOOD,
        {"problems": [{"text": 0, "problem": "It promises too much."}]},
        GOOD,
        CLEAN,
    )
    assert done.error is None
    prompts = studio.modules.claude.prompts
    assert "61 characters" in prompts[1]
    assert "It promises too much." in prompts[3]


def test_a_doubt_that_stays_is_shown_to_the_owner(studio: Studio) -> None:
    doubt = {"problems": [{"text": 1, "problem": "Not sure."}, {"text": 9, "problem": "?"}]}
    done = studio.write(studio.video(), GOOD, doubt, GOOD, doubt, GOOD, doubt)
    assert [item["warning"] for item in done.output["texts"]] == ["", "Text 1: Not sure.", ""]


def test_details_that_stay_wrong_are_refused(studio: Studio) -> None:
    bad = GOOD | {"hashtags": []}
    assert "still breaks a rule" in studio.write(studio.video(), bad, bad, bad).error


def test_lessons_reach_claude(studio: Studio) -> None:
    studio.store.add_lesson(CONCEPT.id, "details", "Start the title with a verb")
    studio.write(studio.video(), GOOD, CLEAN)
    assert "- Start the title with a verb" in studio.modules.claude.prompts[0]


# --- What the app adds ---


def test_the_app_adds_what_every_description_needs(studio: Studio) -> None:
    result = studio.write(studio.video(), GOOD, CLEAN).output
    description = result["description"]
    assert result["title"] == "The Feet That Changed Rome"
    assert description.startswith("A soldier saw his feet. He hid behind a curtain.\n\nSources:")
    assert "Page one, P: https://example.org/one" in description
    assert "https://example.org/against" not in description
    assert VOICE in description
    assert "not real footage" in description
    assert CREDIT in description
    assert "Some Author (https://example.org/guard), CC BY 4.0, modified" in description
    assert description.endswith("#Rome #history")
    assert result["altered"]["answer"] is True
    assert result["for_children"]["answer"] is False


def test_only_models_that_are_shown_are_credited(studio: Studio) -> None:
    description = studio.write(studio.video("man"), GOOD, CLEAN).output["description"]
    assert CREDIT not in description
    assert "3D models:" not in description


def test_another_style_has_other_answers(studio: Studio) -> None:
    studio.concepts[CONCEPT.id] = replace(CONCEPT, style="stylized", for_children=True)
    result = studio.write(studio.video(), GOOD, CLEAN).output
    assert CREDIT not in result["description"]  # the toy soldier is the app's own model
    assert VOICE in result["description"]
    assert result["altered"]["answer"] is False
    assert result["for_children"]["answer"] is True


def test_a_concept_without_voice_or_facts(studio: Studio) -> None:
    video = studio.prepare(MARBLES.id, "marble", {"title": "Race", "story": "Ten marbles race"})
    plain = text("Which marble wins?", [], "It is a question.")
    answer = {"title": plain, "description": [plain], "hashtags": ["marbles", "race"]}
    done = studio.write(video, answer, CLEAN)
    assert done.error is None
    assert done.output["description"] == "Which marble wins?\n\n#marbles #race"
    assert "Ten marbles race" in studio.modules.claude.prompts[0]


# --- The final approval ---


def test_a_description_without_the_notices_cannot_be_approved(studio: Studio) -> None:
    full = studio.write(studio.video(), GOOD, CLEAN).output
    studio.run()
    for missing in (VOICE, CREDIT):
        video = studio.video()
        broken = full | {"description": full["description"].replace(missing, "")}
        studio.store.finish(studio.store.start(video, "details"), broken)
        studio.run()
        assert "The description must say" in studio.last(video).error


def test_a_missing_video_is_explained(studio: Studio) -> None:
    video = studio.video()
    studio.write(video, GOOD, CLEAN)
    (studio.folder / "video.mp4").unlink()
    studio.run()
    assert "Run the Edit step again" in studio.last(video).error


def test_the_owner_sees_everything_and_can_refuse(studio: Studio, small_video: Path) -> None:
    video = studio.video()
    finished = small_video.read_bytes()
    (studio.folder / "video.mp4").write_bytes(finished)
    studio.write(video, GOOD, CLEAN)
    studio.run()
    address = "127.0.0.1:8420"
    built = ("details", "final_approval")
    app = create_app(
        studio.folder / "studio.db", address, studio.concepts, lambda: True, built=built
    )
    with TestClient(app, base_url=f"http://{address}") as browser:
        page = browser.get(f"/videos/{video}").text
        for shown in ("The Feet That Changed Rome", VOICE, CREDIT, "Nothing is uploaded yet"):
            assert shown in page
        place = f"/videos/{video}/final_approval/1/video"
        assert f'src="{place}"' in page
        assert browser.get(place).content == finished

        def click(action: str, note: str) -> str:
            token = page.split('name="form_token" value="')[1].split('"')[0]
            form = {"form_token": token, "attempt": studio.last(video).id, "note": note}
            headers = {"Origin": f"http://{address}"}
            answer = browser.post(
                f"/videos/{video}/final_approval/{action}", data=form, headers=headers
            )
            assert answer.status_code == 200
            return answer.text

        click("refuse", "A shorter title")
        assert studio.store.step(video, "details").state == "waiting"
        studio.write(video, GOOD | {"title": text("Feet of Rome")}, CLEAN)
        question = studio.modules.claude.prompts[-2]
        assert "The owner asked for:\nA shorter title" in question
        assert "The Feet That Changed Rome" in question
        studio.run()
        assert "Feet of Rome" in browser.get(f"/videos/{video}").text
        after = click("approve", "")
        assert "Publish: not built yet" in after
        assert "Upload to YouTube" not in after
        kit = studio.folder / "videos" / str(video) / "publish"
        made = json.loads((kit / "short-curtain.json").read_text("utf-8"))
        assert made["youtube"]["title"] == "Feet of Rome"
        assert made["youtube"]["category"] == "ENTERTAINMENT"  # this video has no fact check
        assert made["rights"]["credits"] == [credit for credit in CONCEPT_CREDITS]
        assert "Ready to post" in after


def test_every_downloaded_model_is_credited() -> None:
    """A licence that asks for a credit must never be forgotten."""
    assets = (ROOT / "assets" / "README.md").read_text(encoding="utf-8")
    credits = " ".join(
        credit
        for kit in KITS.glob("*/kit.toml")
        for model in load_kit(kit, kit.parent).models.values()
        for credit in model.credits.values()
    )
    rows = [line for line in assets.splitlines() if line.startswith("| `")]
    for row in rows:
        link = row.split("](")[1].split(")")[0]
        assert link in credits
