import json
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import edge_tts
import pytest
from library import CONCEPTS, NO_UNIVERSES
from starlette.testclient import TestClient

from shorts_studio.concepts import load_concept
from shorts_studio.dashboard.app import create_app
from shorts_studio.database import open_database
from shorts_studio.demo import FUNCTIONS, add_demo_video, demo_modules
from shorts_studio.fakes import FakeVoice
from shorts_studio.modules import Word
from shorts_studio.narration import (
    NarrationError,
    load_names,
    narrate,
    prepare,
    time_lines,
    time_words,
)
from shorts_studio.paths import PRONUNCIATIONS
from shorts_studio.store import Store
from shorts_studio.voices import EdgeVoice, SavedVoice, VoiceError
from shorts_studio.worker import Worker

NAMES = {"Suetonius": "Sweh-TOE-nee-us"}
LINES = [
    {"id": "line-1", "spoken": "Rome, AD 41 — a well-known curtain."},
    {"id": "line-2", "spoken": ""},
    {"id": "line-3", "spoken": "Suetonius's soldier saw a foot."},
]


def pieces(*texts: str) -> list[Word]:
    return [Word(text, float(i), i + 0.5) for i, text in enumerate(texts)]


def make_job(folder: Path, spoken: str, voice=None):
    lines = [{"id": "line-1", "spoken": spoken}]
    return SimpleNamespace(
        results={"script": {"lines": lines}},
        project=SimpleNamespace(language="en"),
        folder=folder,
        modules=SimpleNamespace(voice=voice or FakeVoice()),
    )


# --- The text and its times ---


def test_a_name_is_respelled_for_the_voice_but_not_in_the_captions():
    text, places = prepare([LINES[0], LINES[2]], NAMES)
    assert text.endswith("curtain. Sweh-TOE-nee-us's soldier saw a foot.")
    assert "Suetonius's" in [place.text for place in places]
    assert all(text[place.start : place.end] for place in places)


def test_part_of_a_word_is_not_a_name():
    text, _ = prepare([{"id": "line-1", "spoken": "Romeo saw Rome."}], {"Rome": "Rohm"})
    assert text == "Romeo saw Rohm."


def test_words_get_their_times_however_the_voice_cuts_them():
    text, places = prepare([LINES[0], LINES[2]], NAMES)
    spoken = pieces(
        *("Rome", "AD", "41", "a", "well", "known", "curtain"),
        *("sweh", "TOE", "nee", "us's", "soldier", "saw", "a", "foot"),
    )
    words = {(w["line"], w["text"]): w for w in time_words(text, places, spoken)}

    assert (words["line-1", "well-known"]["start"], words["line-1", "well-known"]["end"]) == (
        4,
        5.5,
    )
    name = words["line-3", "Suetonius's"]
    assert (name["start"], name["end"]) == (7, 10.5)
    dash = words["line-1", "—"]  # not spoken: it sits between its neighbors
    assert (dash["start"], dash["end"]) == (2.5, 3)
    assert words["line-1", "a"]["start"] == 3
    assert words["line-3", "a"]["start"] == 13

    lines = time_lines(list(words.values()))
    assert lines == [
        {"id": "line-1", "start": 0, "end": 6.5},
        {"id": "line-3", "start": 7, "end": 14.5},
    ]


def test_one_piece_can_cover_two_words():
    text, places = prepare([{"id": "line-1", "spoken": "In AD 41 he hid"}], {})
    words = time_words(text, places, pieces("In", "AD 41", "he", "hid"))
    assert [word["start"] for word in words] == [0, 1, 1, 2, 3]


def test_times_of_another_text_are_refused():
    text, places = prepare([LINES[0]], {})
    with pytest.raises(NarrationError, match="do not match"):
        time_words(text, places, pieces("Something", "else"))


# --- The step ---


def longest(seconds: int):
    return SimpleNamespace(longest=seconds)


def test_a_narration_that_fits_is_not_sped_up(tmp_path):
    result = narrate(make_job(tmp_path, "word " * 20), longest(35), tmp_path)
    assert result["speed"] == 0
    assert result["seconds"] < 35
    assert len(result["words"]) == 20
    assert Path(result["audio"]).is_file()
    assert result["is_draft"] is True
    json.dumps(result)


def test_a_narration_slightly_too_long_is_spoken_faster(tmp_path):
    normal = narrate(make_job(tmp_path, "word " * 50), longest(60), tmp_path)["seconds"]
    result = narrate(make_job(tmp_path, "word " * 50), longest(normal / 1.05), tmp_path)
    assert 0 < result["speed"] <= 12
    assert result["seconds"] <= normal / 1.05


def test_a_narration_much_too_long_is_refused(tmp_path):
    with pytest.raises(NarrationError, match="fewer words"):
        narrate(make_job(tmp_path, "word " * 200), longest(35), tmp_path)


def test_the_real_pronunciation_list_can_be_read():
    assert isinstance(load_names(PRONUNCIATIONS / "en.toml"), dict)


@pytest.mark.parametrize("text", ["[names", "[other]", "[names]\nA = 1", '[names]\n"A B" = "x"'])
def test_a_broken_pronunciation_list_is_explained(tmp_path, text):
    (tmp_path / "en.toml").write_text(text, encoding="utf-8")
    with pytest.raises(NarrationError, match="en.toml"):
        load_names(tmp_path / "en.toml")


# --- Keeping the audio ---


class CountingVoice(FakeVoice):
    def __init__(self, voice: str = "silence"):
        self.voice, self.asked = voice, []

    def speak(self, text, audio, speed=0):
        self.asked.append((text, speed))
        return super().speak(text, audio, speed)


def used(folder: Path) -> dict[str, int]:
    with closing(open_database(folder / "studio.db")) as connection:
        return Store(connection).voice_use()


def test_the_same_text_is_never_sent_twice(tmp_path):
    real = CountingVoice()
    first = SavedVoice(real, tmp_path).speak("Hello Rome", tmp_path / "1")
    again = SavedVoice(real, tmp_path).speak("Hello Rome", tmp_path / "2")

    assert real.asked == [("Hello Rome", 0)]
    assert again.words == first.words and again.seconds == first.seconds
    assert again.audio == tmp_path / "2"
    assert (tmp_path / "1").read_bytes() == (tmp_path / "2").read_bytes()
    assert used(tmp_path) == {"fake": 10}


def test_another_text_speed_or_voice_is_asked_again(tmp_path):
    real = CountingVoice()
    saved = SavedVoice(real, tmp_path)
    saved.speak("Hello", tmp_path / "a")
    saved.speak("Hello!", tmp_path / "a")
    saved.speak("Hello", tmp_path / "a", 5)
    other = CountingVoice("other")
    SavedVoice(other, tmp_path).speak("Hello", tmp_path / "a")
    assert (len(real.asked), len(other.asked)) == (3, 1)
    assert used(tmp_path) == {"fake": 21}


def test_a_damaged_copy_is_asked_again(tmp_path):
    real = CountingVoice()
    SavedVoice(real, tmp_path).speak("Hello", tmp_path / "a")
    next((tmp_path / "voice").glob("*.json")).write_text("{", encoding="utf-8")
    SavedVoice(real, tmp_path).speak("Hello", tmp_path / "a")
    assert len(real.asked) == 2


# --- edge-tts, replaced by a pretend one ---


def pretend_edge(monkeypatch, *answer, error=None):
    asked = {}

    class Communicate:
        def __init__(self, text, voice, **options):
            asked.update(options, text=text, voice=voice)

        def stream_sync(self):
            yield from answer
            if error:
                raise error

    monkeypatch.setattr(edge_tts, "Communicate", Communicate)
    return asked


SOUND = {"type": "audio", "data": b"x" * 6000}
WORD = {"type": "WordBoundary", "offset": 1_000_000, "duration": 5_000_000, "text": "Rome"}


def test_the_draft_voice_gives_sound_and_word_times(monkeypatch, tmp_path):
    asked = pretend_edge(monkeypatch, SOUND, WORD, SOUND)
    speech = EdgeVoice().speak("Rome", tmp_path / "a", 4)
    assert asked["rate"] == "+4%"
    assert asked["boundary"] == "WordBoundary"
    assert asked["voice"] == "en-US-AvaMultilingualNeural"
    assert speech.words == (Word("Rome", 0.1, 0.6),)
    assert speech.seconds == 2.0
    assert speech.is_draft
    assert (tmp_path / "a").stat().st_size == 12000


def test_a_voice_that_fails_is_explained_and_nothing_is_kept(monkeypatch, tmp_path):
    pretend_edge(monkeypatch, SOUND, error=OSError("no network"))
    with pytest.raises(VoiceError, match="no network"):
        SavedVoice(EdgeVoice(), tmp_path).speak("Rome", tmp_path / "a")
    assert not (tmp_path / "a").exists()
    assert not list((tmp_path / "voice").glob("*.json"))


def test_sound_without_word_times_is_refused(monkeypatch, tmp_path):
    pretend_edge(monkeypatch, SOUND)
    with pytest.raises(VoiceError, match="no word timings"):
        EdgeVoice().speak("Rome", tmp_path / "a")


# --- With the worker and the dashboard ---


def test_the_owner_can_listen_in_the_dashboard(tmp_path):
    concept = load_concept(CONCEPTS / "last_60_seconds", NO_UNIVERSES)
    with closing(open_database(tmp_path / "studio.db")) as connection:
        store = Store(connection)
        video = add_demo_video(store)
        only = {
            name: FUNCTIONS[name]
            for name in ("market_study", "universe", "idea", "fact_check", "script")
        }
        # This voice only has a narrator.
        written = FUNCTIONS["script"]
        only["script"] = lambda job: (
            written(job)
            | {"lines": [line | {"speaker": "narrator"} for line in written(job)["lines"]]}
        )
        only["voice"] = lambda job: narrate(job, concept, PRONUNCIATIONS)
        modules = demo_modules()
        saved = SavedVoice(FakeVoice(), tmp_path)
        worker = Worker(store, only, type(modules)(**(vars(modules) | {"voice": saved})), tmp_path)
        for step in ("universe", "idea", "script"):
            while worker.run_next():
                pass
            choice = {"choice": 0} if step == "idea" else {}
            store.approve(video, step, store.attempts(video, step)[-1].id, **choice)
        while worker.run_next():
            pass
        assert store.attempts(video, "voice")[-1].state == "done"

    address = "127.0.0.1:8420"
    app = create_app(tmp_path / "studio.db", address, {concept.name: concept}, lambda: True)
    with TestClient(app, base_url=f"http://{address}") as browser:
        page = browser.get(f"/videos/{video}").text
        assert f'src="/videos/{video}/voice/1"' in page
        assert "draft voice" in page
        assert "Characters sent to fake this month" in page
        sound = browser.get(f"/videos/{video}/voice/1")
        assert sound.headers["content-type"] == "audio/wav"
        assert sound.content.startswith(b"RIFF")
        part = browser.get(f"/videos/{video}/voice/1", headers={"Range": "bytes=0-3"})
        assert (part.status_code, part.content) == (206, b"RIFF")
        for wrong in ("voice/0", "voice/2", "voice/-1"):
            assert browser.get(f"/videos/{video}/{wrong}").status_code == 404
