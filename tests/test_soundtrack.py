"""The music and the effects under the voice. The composer is always pretend."""

import json
import re
import wave
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from starlette.testclient import TestClient
from test_texts import PLAN, WORDS
from theatre import CONCEPT

from shorts_studio import composer, effects, soundtrack
from shorts_studio.dashboard.app import create_app
from shorts_studio.database import open_database
from shorts_studio.effects import RATE
from shorts_studio.fakes import FakeClaude, _tone, fake_modules
from shorts_studio.modules import Modules, MusicError
from shorts_studio.real_steps import real_functions
from shorts_studio.store import Store
from shorts_studio.worker import Job, Worker

ADDRESS = "127.0.0.1:8420"
MUSICAL = replace(CONCEPT, steps=("voice", "shot_list", "storyboard", "soundtrack", "preview"))
STEPS = ["voice", "shot_list", "storyboard", "soundtrack"]
OFFER = {"styles": [{"style": name, "why": f"Why {name}."} for name in ("waltz", "jazz", "folk")]}
CUE = {"effect": "thud", "shot": 2, "after": 0.5, "seconds": 0, "loudness": "normal", "why": "Door"}
SOUND = {"energies": [1, 1], "hits": [2], "cues": [CUE], "summary": "Calm."}


class PretendComposer:
    """A quiet tone instead of music."""

    def __init__(self):
        self.approved: list[Path] = []
        self.orders: list[dict] = []
        self.problem: Exception | None = None

    def samples(self, styles, folder: Path):
        if self.problem:
            raise self.problem
        made = {}
        for style in styles:
            made[style] = folder / f"{style}-s1" / "sample.wav"
            made[style].parent.mkdir(parents=True, exist_ok=True)
            _tone(made[style], 0.5, 300)
        return made

    def approve(self, sample: Path) -> Path:
        self.approved.append(sample)
        note = sample.parent.with_name("approved.json")
        note.write_text(json.dumps({"sample": str(sample)}), encoding="utf-8")
        return note

    def compose(self, approved: Path, spec, folder: Path) -> Path:
        if self.problem:
            raise self.problem
        assert approved.is_file()
        self.orders.append(spec)
        folder.mkdir(parents=True, exist_ok=True)
        _tone(folder / "music.wav", spec["duration"], 300)
        return folder / "music.wav"


class Studio:
    def __init__(self, connection, folder: Path):
        self.folder, self.store = folder, Store(connection)
        self.composer, self.claude = PretendComposer(), FakeClaude()
        self.offered = None
        voice = folder / "voice.wav"
        _tone(voice, 1.6, 440)
        self.voice = {"words": WORDS, "lines": [], "seconds": 2.0, "audio": str(voice)}
        self.new_video()

    def new_video(self) -> None:
        self.video = self.store.create_project(CONCEPT.id, "Hall", ["script", *STEPS])

    def modules(self) -> Modules:
        made = vars(fake_modules()) | {"claude": self.claude, "music": self.composer}
        return Modules(**made)

    def run(self) -> None:
        def storyboard(job: Job):
            self.offered = soundtrack.offer(job, MUSICAL)
            shown = {"plan": PLAN, "changes": [], "music": self.offered}
            return shown

        functions = {
            "script": lambda job: {"facts": {}, "lines": []},
            "voice": lambda job: self.voice,
            "shot_list": lambda job: PLAN,
            "storyboard": storyboard,
            "soundtrack": real_functions({CONCEPT.id: MUSICAL})["soundtrack"],
        }
        worker = Worker(self.store, functions, self.modules(), self.folder)
        while worker.run_next():
            pass
        if self.store.step(self.video, "script").state == "needs_approval":
            self.store.approve(self.video, "script", self.last("script").id)
            self.run()

    def last(self, step: str = "soundtrack"):
        return self.store.attempts(self.video, step)[-1]

    def decision(self) -> dict:
        return soundtrack.decision(self.folder, CONCEPT.id)


@pytest.fixture
def studio(tmp_path: Path):
    with closing(open_database(tmp_path / "studio.db")) as connection:
        yield Studio(connection, tmp_path)


@pytest.fixture
def browser(studio):
    app = create_app(
        studio.folder / "studio.db",
        ADDRESS,
        {CONCEPT.id: MUSICAL},
        lambda: True,
        composer=studio.composer,
    )
    with TestClient(app, base_url=f"http://{ADDRESS}", follow_redirects=False) as client:
        yield client


def approve(studio, browser, music: str = ""):
    page = f"/videos/{studio.video}"
    token = re.search(r'name="form_token" value="([^"]+)"', browser.get(page).text)[1]
    form = {"form_token": token, "attempt": studio.last("storyboard").id, "music": music}
    headers = {"origin": f"http://{ADDRESS}"}
    return browser.post(f"{page}/storyboard/approve", data=form, headers=headers)


# --- The choice of the owner ---


def test_the_owner_chooses_the_music_once(studio, browser) -> None:
    studio.claude.answers = [OFFER, SOUND]
    studio.run()
    page = browser.get(f"/videos/{studio.video}").text
    assert "Why waltz." in page
    assert 'value="waltz" checked' not in page  # the app never chooses for the owner
    sample = browser.get(f"/videos/{studio.video}/storyboard/1/music/waltz")
    assert sample.headers["content-type"] == "audio/wav"
    assert browser.get(f"/videos/{studio.video}/storyboard/1/music/rock").status_code == 404
    assert not studio.composer.approved
    assert approve(studio, browser, "waltz").status_code == 303
    assert [path.parent.name for path in studio.composer.approved] == ["waltz-s1"]
    studio.run()
    assert studio.last().output["music"] == "waltz"

    studio.new_video()
    studio.claude.answers = [SOUND]
    studio.run()  # nothing is asked again
    assert studio.offered == {"current": studio.decision(), "samples": []}
    assert "as you chose" in browser.get(f"/videos/{studio.video}").text


def test_without_a_choice_there_is_no_music(studio, browser) -> None:
    studio.claude.answers = [OFFER, SOUND]
    studio.run()
    approve(studio, browser)
    studio.run()
    assert studio.last().output["music"] is None
    assert not studio.composer.orders
    assert "This video has no music" in studio.claude.prompts[-1]
    studio.new_video()
    studio.run()
    assert len(studio.offered["samples"]) == 3  # the same samples, without a question
    assert len(studio.claude.prompts) == 2


def test_the_owner_can_ask_for_other_music(studio, browser) -> None:
    studio.claude.answers = [OFFER, SOUND]
    studio.run()
    approve(studio, browser, "others")
    studio.run()
    studio.new_video()
    studio.claude.answers = [{"styles": [{"style": "celtic", "why": "It dances."}]}, SOUND]
    studio.run()
    offered = [sample["style"] for sample in studio.offered["samples"]]
    assert offered[0] == "celtic"  # the app completes a short answer
    assert len(offered) == 3
    assert not {"waltz", "jazz", "folk"} & {*offered}
    approve(studio, browser, "celtic")
    studio.run()
    studio.new_video()
    studio.claude.answers = [SOUND]
    studio.run()
    approve(studio, browser, "others")
    studio.run()
    assert studio.last().output["music"] == "celtic"  # until there is another
    assert studio.decision()["ask_again"]


def test_no_music_is_a_choice_too(studio, browser) -> None:
    studio.claude.answers = [OFFER, SOUND]
    studio.run()
    approve(studio, browser, "none")
    assert studio.decision() == {"style": None}
    studio.run()
    assert studio.last().output["music"] is None


def test_wrong_music_is_refused(studio, browser) -> None:
    studio.claude.answers = [OFFER]
    studio.run()
    assert approve(studio, browser, "../../secret").status_code == 409
    assert studio.store.step(studio.video, "storyboard").state == "needs_approval"


def test_samples_that_fail_never_stop_the_storyboard(studio, browser) -> None:
    studio.composer.problem = MusicError("No room on the disk")
    studio.claude.answers = [OFFER]
    studio.run()
    assert studio.last("storyboard").error is None
    assert "No room on the disk" in browser.get(f"/videos/{studio.video}").text


# --- The plan and the sound ---


def test_the_plan_becomes_an_order_for_the_composer(studio, browser) -> None:
    studio.claude.answers = [OFFER, SOUND]
    studio.run()
    approve(studio, browser, "jazz")
    studio.run()
    [order] = studio.composer.orders
    assert order["duration"] == 2.0
    assert order["sections"][-1]["energy"] == 0
    assert all(hit < order["sections"][-1]["at"] for hit in order["hits"])
    [cue] = studio.last().output["cues"]
    assert (cue["effect"], cue["at"]) == ("thud", 1.5)
    with wave.open(studio.last().output["audio"]) as file:
        assert file.getnframes() / file.getframerate() == pytest.approx(2.0)
    page = f"/videos/{studio.video}"
    assert "Thud" in browser.get(page).text
    assert browser.get(f"{page}/soundtrack/1/sound").headers["content-type"] == "audio/wav"


def test_mistakes_go_back_to_claude_and_then_the_sound_is_simple(studio, browser) -> None:
    wrong = SOUND | {"cues": [CUE | {"shot": 9}]}
    studio.claude.answers = [OFFER, *[wrong] * soundtrack.DRAFTS]
    studio.run()
    approve(studio, browser)
    studio.run()
    assert "names a shot that does not exist" in studio.claude.prompts[2]
    done = studio.last()
    assert done.error is None
    assert done.output["cues"] == []
    assert "it is simple" in done.output["problem"]


def test_music_that_fails_leaves_the_voice(studio, browser) -> None:
    studio.claude.answers = [OFFER, SOUND]
    studio.run()
    approve(studio, browser, "jazz")
    studio.composer.problem = MusicError("It broke")
    studio.run()
    assert studio.last().output["music"] is None
    assert "It broke" in studio.last().output["problem"]


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"energies": [1]}, "2 numbers"),
        ({"energies": [1, 4]}, "from 0 to 3"),
        ({"energies": [1, 2]}, "lasts only"),
        ({"hits": [1]}, "never the first"),
        ({"cues": [CUE] * 9}, "at most 8"),
        ({"cues": [CUE | {"loudness": "strong"}] * 2}, "Only one"),
        ({"cues": [CUE | {"after": 1.0}]}, "outside its shot"),
        ({"cues": [CUE | {"effect": "wind"}]}, "how long"),
    ],
)
def test_the_code_checks_the_plan(change, reason) -> None:
    assert not soundtrack.find_problems(SOUND, PLAN["shots"])
    assert reason in " ".join(soundtrack.find_problems(SOUND | change, PLAN["shots"]))


@pytest.mark.parametrize("name", [*effects.SHORT, *effects.LONG])
def test_every_effect_is_a_real_sound(name) -> None:
    sound = effects.make(name, 1.0)
    assert np.max(np.abs(sound)) == pytest.approx(1)
    assert abs(sound[-1]) < 0.01
    assert np.array_equal(sound, effects.make(name, 1.0))


def _level(samples: np.ndarray) -> float:
    return 20 * np.log10(np.sqrt(np.mean(samples**2)) + 1e-9)


def test_the_voice_stays_above_the_music(tmp_path: Path) -> None:
    voice, music, made = (tmp_path / f"{name}.wav" for name in ("voice", "music", "made"))
    _tone(voice, 2.0, 440)
    _tone(music, 6.0, 1200)
    words = [{"start": 0.2, "end": 2.2}]
    effects.mix(voice, words, music, [], 6.0, made)
    with wave.open(str(made)) as file:
        data = np.frombuffer(file.readframes(file.getnframes()), "<i2").reshape(-1, 2)[:, 0] / 32768

    def loud(start: float, tone: int) -> float:
        part = data[int(start * RATE) : int((start + 1) * RATE)]
        return _level(effects._band(part, tone * 0.85, tone * 1.15))

    assert loud(0.7, 440) - loud(0.7, 1200) > 12  # while someone speaks
    assert loud(4.0, 1200) - loud(0.7, 1200) > 5  # it comes back up in the silence


def test_short_silences_belong_to_the_speech() -> None:
    words = [{"start": 0, "end": 1}, {"start": 1.3, "end": 2}, {"start": 3, "end": 4}]
    assert effects.speech(words) == [(0, 2), (3, 4)]


# --- The script of the skill ---


def test_the_script_gets_our_ffmpeg_and_no_key(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    found = composer.Composer(tmp_path)._environment()
    assert "secret" not in found.values()
    path = next(value for name, value in found.items() if name.upper() == "PATH")
    assert path.startswith(str(tmp_path / "tools"))
    assert next((tmp_path / "tools").glob("ffmpeg*")).stat().st_size > 1_000_000


def test_a_script_that_stops_is_explained(tmp_path: Path) -> None:
    with pytest.raises(MusicError, match="Pretend"):  # as the script of the pretend skill says
        composer.Composer(tmp_path).samples(["waltz"], tmp_path / "samples")
