"""The music and the effects under the voice. The musicians are always pretend."""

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

from shorts_studio import composer, effects, music_check, soundtrack
from shorts_studio.dashboard.app import create_app
from shorts_studio.database import open_database
from shorts_studio.effects import RATE
from shorts_studio.fakes import FakeClaude, FakeMusician, _tone, fake_modules
from shorts_studio.modules import Modules, MusicError
from shorts_studio.real_steps import real_functions
from shorts_studio.store import Store
from shorts_studio.worker import Worker

ADDRESS = "127.0.0.1:8420"
STEPS = ("voice", "shot_list", "storyboard", "soundtrack", "preview")
MUSICAL = replace(CONCEPT, steps=STEPS)
CUE = {"effect": "thud", "shot": 2, "after": 0.5, "seconds": 0, "loudness": "normal", "why": "Door"}
MUSIC = {"direction": "Warm strings.", "description": "warm strings, slow piano, calm", "bpm": 80}
MUSIC |= {"key": "D minor", "beats": 4, "style": "waltz", "lead": "own", "texture": "own"}
MUSIC |= {"new_music": True, "silent": False}
SOUND = {"energies": [1, 1], "hits": [2], "cues": [CUE], "summary": "Calm.", "music": MUSIC}


class Studio:
    def __init__(self, connection, folder: Path):
        self.folder, self.store = folder, Store(connection)
        self.model, self.skill, self.claude = FakeMusician(), FakeMusician("skill"), FakeClaude()
        voice = folder / "voice.wav"
        _tone(voice, 1.6, 440)
        self.voice = {"words": WORDS, "lines": [], "seconds": 2.0, "audio": str(voice)}
        self.new_video()

    def new_video(self) -> None:
        self.video = self.store.create_project(CONCEPT.id, "Hall", ["script", *STEPS])

    def modules(self) -> Modules:
        music = (self.model, self.skill)
        return Modules(**vars(fake_modules()) | {"claude": self.claude, "music": music})

    def run(self, *answers) -> dict:
        """Runs until the preview waits for the owner, and returns what the step made."""
        self.claude.answers += answers
        functions = {
            "script": lambda job: {"facts": {}, "lines": []},
            "voice": lambda job: self.voice,
            "shot_list": lambda job: PLAN,
            "storyboard": lambda job: {"plan": PLAN, "changes": []},
            "soundtrack": real_functions({CONCEPT.id: MUSICAL})["soundtrack"],
            "preview": lambda job: {"made": True},
        }
        worker = Worker(self.store, functions, self.modules(), self.folder)
        while worker.run_next():
            step = self.store.current_step(self.video)
            if step and step.name != "preview" and step.state == "needs_approval":
                last = self.store.attempts(self.video, step.name)[-1]
                self.store.approve(self.video, step.name, last.id)
        made = self.last()
        assert made.error is None
        return made.output

    def last(self, step: str = "soundtrack"):
        return self.store.attempts(self.video, step)[-1]

    def refuse(self, note: str) -> None:
        shown = self.last("preview").id
        self.store.reject(self.video, "preview", shown, note, "soundtrack")
        self.store.retry(self.video, "soundtrack")

    def direction(self) -> dict:
        return soundtrack.direction(self.folder, CONCEPT.id)


@pytest.fixture
def studio(tmp_path: Path):
    with closing(open_database(tmp_path / "studio.db")) as connection:
        yield Studio(connection, tmp_path)


@pytest.fixture
def browser(studio):
    concepts = {CONCEPT.id: MUSICAL}
    app = create_app(studio.folder / "studio.db", ADDRESS, concepts, lambda: True)
    with TestClient(app, base_url=f"http://{ADDRESS}", follow_redirects=False) as client:
        yield client


def click(studio, browser, answer: str, attempt: int | None = None):
    page = f"/videos/{studio.video}"
    token = re.search(r'name="form_token" value="([^"]+)"', browser.get(page).text)[1]
    form = {"form_token": token, "attempt": attempt or studio.last().id, "answer": answer}
    headers = {"origin": f"http://{ADDRESS}"}
    return browser.post(f"{page}/soundtrack/music", data=form, headers=headers)


# --- Claude chooses the music ---


def test_a_video_gets_music_without_any_click(studio, browser) -> None:
    made = studio.run(SOUND)
    assert made["problem"] is None
    assert made["music"]["by"] == "ace-step"
    assert len(made["music"]["versions"]) == 2
    assert not studio.skill.orders
    assert studio.direction() == {"text": "Warm strings.", "none": False}
    page = browser.get(f"/videos/{studio.video}").text
    assert "Warm strings, slow piano, calm" in page
    for version, status in ((1, 200), (2, 200), (3, 404), (0, 404)):
        address = f"/videos/{studio.video}/soundtrack/1/music/{version}"
        assert browser.get(address).status_code == status


def test_a_series_keeps_its_music_and_another_one_differs(studio) -> None:
    studio.run(SOUND)
    studio.new_video()
    studio.run(SOUND | {"music": MUSIC | {"direction": "Loud brass."}})
    assert "is decided: Warm strings." in studio.claude.prompts[-1]
    assert studio.direction()["text"] == "Warm strings."
    soundtrack._write(soundtrack.home(studio.folder, "other") / "direction.json", {"text": "Lutes"})
    studio.new_video()
    studio.run(SOUND)
    assert (
        "OTHER SERIES. This one must sound clearly different:\n- Lutes"
        in (studio.claude.prompts[-1])
    )


def test_the_version_that_measures_better_is_used(studio, monkeypatch) -> None:
    real = music_check.fit

    def fit(*arguments):
        made = real(*arguments)
        return replace(made, points=5.0 if made.audio.name == "music-1.wav" else 1.0)

    monkeypatch.setattr(music_check, "fit", fit)
    assert studio.run(SOUND)["music"]["used"] == 1


def test_the_skill_is_the_backup(studio, browser) -> None:
    studio.model.why_missing = "It is not installed"
    made = studio.run(SOUND)
    assert made["music"]["by"] == "skill"
    [(order, spec, _)] = studio.skill.orders
    assert order["style"] == "waltz"
    assert spec["sections"][-1]["energy"] == 0
    assert all(hit < spec["sections"][-1]["at"] for hit in spec["hits"])
    page = browser.get(f"/videos/{studio.video}").text
    assert "It is not installed" in page
    assert "Composed a piece: waltz" in page  # the skill at work


def test_a_model_that_breaks_is_replaced_too(studio) -> None:
    studio.model.problem = "No memory"
    made = studio.run(SOUND)
    assert made["music"]["by"] == "skill"
    assert "No memory" in made["music"]["why_not_the_best"]


def test_music_that_fails_leaves_the_voice(studio) -> None:
    studio.model.problem = studio.skill.problem = "It broke"
    made = studio.run(SOUND)
    assert made["music"] is None
    assert "It broke" in made["problem"]


def test_an_app_without_musicians_still_has_effects(studio) -> None:
    studio.modules = lambda: replace(fake_modules(), claude=studio.claude, music=())
    made = studio.run({name: value for name, value in SOUND.items() if name != "music"})
    assert made["music"] is None
    assert made["cues"]


# --- The owner changes it ---


def test_the_owner_takes_the_other_version(studio, browser) -> None:
    first = studio.run(SOUND)
    used = first["music"]["used"]
    assert click(studio, browser, "other").status_code == 303
    made = studio.run()  # Claude is not asked
    assert made["music"]["used"] == 1 - used
    assert len(studio.model.orders) == 2  # nothing is made again
    assert made["cues"] == first["cues"]
    studio.refuse("A softer door")
    again = SOUND | {
        "music": MUSIC | {"new_music": False, "description": "something else entirely"}
    }
    made = studio.run(again)
    assert made["music"]["used"] == 1 - used  # a note on the effects keeps the music
    assert len(studio.model.orders) == 2


def test_the_owner_asks_for_other_music_in_words(studio) -> None:
    studio.run(SOUND)
    studio.refuse("Something happier, for the whole series")
    happy = MUSIC | {"direction": "Happy flutes."}
    made = studio.run(SOUND | {"music": happy})  # the same words still give another piece
    assert "Something happier" in studio.claude.prompts[-1]
    assert studio.direction()["text"] == "Happy flutes."
    assert made["plan"]["music"]["take"] == 2
    assert len({seed for _, _, seed in studio.model.orders}) == 4


def test_no_music_in_a_series_is_respected(studio, browser) -> None:
    studio.run(SOUND)
    click(studio, browser, "none")
    made = studio.run()
    assert made["music"] is None
    assert made["problem"] is None
    assert "as you chose for this series" in browser.get(f"/videos/{studio.video}").text
    video = studio.video
    studio.new_video()
    plain = {name: value for name, value in SOUND.items() if name != "music"}
    assert studio.run(plain)["music"] is None
    assert "YOU ALSO CHOOSE THE MUSIC" not in studio.claude.prompts[-1]
    studio.video = video
    click(studio, browser, "again")
    assert studio.run()["music"]["by"] == "ace-step"
    assert studio.direction()["text"] == "Warm strings."


def test_no_music_in_one_video_is_asked_in_words(studio) -> None:
    studio.run(SOUND)
    studio.refuse("No music in this one")
    made = studio.run(SOUND | {"music": MUSIC | {"silent": True}})
    assert made["music"] is None
    assert not studio.direction()["none"]


def test_wrong_clicks_are_refused(studio, browser) -> None:
    studio.model.why_missing = "No"
    studio.run(SOUND)
    assert click(studio, browser, "other").status_code == 409  # the skill makes one version
    assert click(studio, browser, "../../secret").status_code == 409
    assert click(studio, browser, "none", attempt=1).status_code == 409
    assert not studio.direction()["none"]
    assert len(studio.store.attempts(studio.video, "soundtrack")) == 1


def test_an_interrupted_piece_is_made_again(studio) -> None:
    order, spec = MUSIC | {"take": 1}, {"duration": 2.0}
    path = soundtrack._piece(studio.folder, studio.model, order, spec, 101)
    assert soundtrack._piece(studio.folder, studio.model, order, spec, 101) == path
    assert len(studio.model.orders) == 1
    left = path.parent.with_name(f"{path.parent.name}.new")
    path.parent.rename(left)
    assert soundtrack._piece(studio.folder, studio.model, order, spec, 101) == path
    assert not left.exists()


# --- The plan and the sound ---


def test_the_effects_are_placed_and_the_length_is_exact(studio, browser) -> None:
    made = studio.run(SOUND)
    [cue] = made["cues"]
    assert (cue["effect"], cue["at"]) == ("thud", 1.5)
    with wave.open(made["audio"]) as file:
        assert file.getnframes() / file.getframerate() == pytest.approx(2.0)
    page = f"/videos/{studio.video}"
    assert "Thud" in browser.get(page).text
    assert browser.get(f"{page}/soundtrack/1/sound").headers["content-type"] == "audio/wav"


def test_mistakes_go_back_to_claude_and_then_the_sound_is_simple(studio) -> None:
    wrong = SOUND | {"cues": [CUE | {"shot": 9}]}
    made = studio.run(*[wrong] * soundtrack.DRAFTS)
    assert "names a shot that does not exist" in studio.claude.prompts[1]
    assert made["cues"] == []
    assert "it is simple" in made["problem"]


def _measure(monkeypatch, *levels: float) -> None:
    """The mix answers with these levels of its effects, one after the other."""
    real, left = effects.mix, [*levels]

    def mix(voice, words, music, cues, *rest):
        heard = real(voice, words, music, cues, *rest)
        return replace(heard, effects=[(left.pop(0), -10.0) for _ in cues])

    monkeypatch.setattr(effects, "mix", mix)


def test_claude_corrects_what_nobody_would_hear(studio, browser, monkeypatch) -> None:
    _measure(monkeypatch, -40.0, -5.0)
    plain = {name: value for name, value in SOUND.items() if name != "music"}
    better = plain | {"cues": [CUE | {"loudness": "strong"}]}
    made = studio.run(SOUND, better)
    assert "40 dB under the rest" in studio.claude.prompts[-1]
    assert made["cues"][0]["loudness"] == "strong"
    assert made["music"]["order"]["description"] == MUSIC["description"]
    assert len(studio.model.orders) == 2  # the music is not made again
    assert "Claude corrected it" in browser.get(f"/videos/{studio.video}").text


def test_an_effect_that_stays_hidden_is_left_out(studio, monkeypatch) -> None:
    _measure(monkeypatch, *[-40.0] * 3)
    plain = {name: value for name, value in SOUND.items() if name != "music"}
    made = studio.run(SOUND, plain, plain)
    assert made["cues"] == made["plan"]["cues"] == []
    assert made["changes"][-1]["fix"] == "It was left out"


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
        ({"cues": [CUE | {"effect": "rise", "shot": 1}]}, "cannot be this early"),
        ({"cues": [CUE | {"effect": "shimmer", "after": 0.9}]}, "cut by the end"),
        ({"music": MUSIC | {"description": "Sad"}}, '"description"'),
        ({"music": MUSIC | {"bpm": 500}}, '"bpm"'),
        ({"music": MUSIC | {"key": "H minor"}}, '"key"'),
        ({"music": MUSIC | {"beats": 7}}, '"beats"'),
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
        return _level(effects.band(part, tone * 0.85, tone * 1.15))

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
        composer.Composer(tmp_path).make(MUSIC, {"duration": 9}, 1, tmp_path / "made")


def test_only_known_names_change_a_style() -> None:
    plain = {"lead": composer.OWN, "texture": composer.OWN}
    assert composer._change(plain) == {}
    assert composer._change({"lead": "../flute", "texture": "fire"}) == {}
    changed = composer._change({"lead": "cello", "texture": "rain"})
    assert (changed["lead"]["inst"], changed["texture"]) == ("cello", "rain")


# --- Fitting and measuring a piece ---


def _piece(path: Path, *parts: tuple[float, float]) -> Path:
    """Parts of a sound: how many seconds, and how loud."""
    made = [
        np.sin(2 * np.pi * 220 * np.arange(round(seconds * RATE)) / RATE) * loud
        for seconds, loud in parts
    ]
    effects.write(path, np.repeat(np.concatenate(made)[:, None], 2, axis=1))
    return path


def test_a_piece_gets_the_length_of_the_video(tmp_path: Path) -> None:
    piece = _piece(tmp_path / "long.wav", (0.5, 0), (6, 0.5))
    made = music_check.fit(piece, 4.0, [], tmp_path / "made.wav", trim=True)
    sound = effects.read(made.audio)
    assert len(sound) == 4 * RATE
    assert np.abs(sound[: RATE // 10]).max() > 0.4  # the silence at the start is gone
    assert np.abs(sound[-RATE // 20 :]).max() < 0.05
    assert "fades out" in made.notes[0]


def test_what_is_wrong_with_a_piece_costs_points(tmp_path: Path) -> None:
    made = tmp_path / "made.wav"

    def points(*parts) -> float:
        return music_check.fit(_piece(tmp_path / "p.wav", *parts), 6.0, [], made, trim=True).points

    good = points((5.5, 0.5), (0.5, 0))
    assert good < points((8, 0.5))  # it must be cut
    assert points((8, 0.5)) < points((2, 0.5), (1.5, 0), (4, 0.5))  # it has a hole
    assert points((8, 0.5)) < points((3, 0.5), (3, 0))  # it stops too early


@pytest.mark.parametrize("broken", [0.0, np.nan])
def test_a_silent_or_broken_piece_is_refused(tmp_path: Path, monkeypatch, broken) -> None:
    monkeypatch.setattr(music_check, "read", lambda _: np.full((RATE, 2), broken))
    with pytest.raises(MusicError, match="silent or broken"):
        music_check.fit(tmp_path / "p.wav", 1.0, [], tmp_path / "made.wav", trim=True)


# --- What is measured in the mix ---


def test_loud_music_goes_down_until_the_voice_is_clear(tmp_path: Path) -> None:
    voice, music, made = (tmp_path / f"{name}.wav" for name in ("voice", "music", "made"))
    _tone(voice, 2.0, 440)
    _tone(music, 4.0, 300)
    words = [{"start": 0.2, "end": 2.2}]
    usual = effects.mix(voice, words, music, [], 4.0, made)
    assert usual.voice_over_music > effects.VOICE_ABOVE
    loud = effects.mix(voice, words, music, [], 4.0, made, [(0, 15.0)])
    assert loud.voice_over_music == effects.VOICE_ABOVE


def test_the_music_follows_the_energies(tmp_path: Path) -> None:
    voice, music, made = (tmp_path / f"{name}.wav" for name in ("voice", "music", "made"))
    _tone(voice, 0.1, 440)
    _tone(music, 8.0, 300)
    effects.mix(voice, [], music, [], 8.0, made, [(0, -8.0), (4, 2.0)])
    sound = effects.read(made)[:, 0]
    change = _level(sound[6 * RATE : 7 * RATE]) - _level(sound[2 * RATE : 3 * RATE])
    assert change == pytest.approx(10, abs=0.5)
