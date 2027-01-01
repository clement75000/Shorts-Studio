import json
import threading
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from library import CONCEPTS, NO_UNIVERSES

from shorts_studio import casting, sound, ttsforfree, voice_tools
from shorts_studio.casting import BadCast, choose_voices, skill_rules
from shorts_studio.concepts import load_concept
from shorts_studio.database import open_database
from shorts_studio.fakes import FakeActors, FakeClaude, FakeCompany
from shorts_studio.modules import Actor, Part, Take, VoiceError, VoiceUnavailable, Word
from shorts_studio.narration import NarrationError, heard_words, narrate, prepare
from shorts_studio.store import Store
from shorts_studio.ttsforfree import (
    JobFailed,
    LostAnswer,
    Reply,
    ServiceError,
    TTSForFree,
    sign_in,
)
from shorts_studio.voices import ChosenVoice, SavedActors, VoiceSettings, save_settings

CONCEPT = load_concept(CONCEPTS / "tiny_stories", NO_UNIVERSES)
AVA = "AvaMultilingual (Natural)  (United States)"
GUY = "Guy (Natural)  (United States)"
PARTS = [Part("Hello there.", AVA), Part("Good evening.", GUY)]


class Service:
    """A pretend TTSForFree. It changes its codes and its sign-in all the time, as the real one."""

    def __init__(self):
        self.calls, self.jobs, self.renewed = [], {}, 0
        self.credits, self.lose_next, self.status, self.error = 2000, False, "SUCCESS", None

    def __call__(self, method, url, body, headers) -> Reply:
        parts = urlsplit(url)
        if parts.hostname == "cdn.ttsforfree.com":
            assert "Authorization" not in headers
            return Reply(200, f"sound of {parts.path}".encode())
        assert parts.hostname == ttsforfree.HOST
        if parts.path == "/oauth/register":
            return Reply(201, b'{"client_id": "me"}')
        if parts.path == "/oauth/token":
            return self.token({k: v[0] for k, v in parse_qs(body.decode()).items()})
        if parts.path == "/oauth/revoke":
            return Reply(200, b"")
        if headers["Authorization"] != f"Bearer access-{self.renewed}":
            return Reply(401, b"{}")
        call = json.loads(body)["params"]
        self.calls.append(call["name"])
        if self.error:
            return self.error
        found = getattr(self, call["name"])(**call["arguments"])
        if call["name"] == "multi_voice_to_speech" and self.lose_next:
            self.lose_next = False
            raise LostAnswer("no answer")
        text = json.dumps(found)
        result = {"content": [{"type": "text", "text": text}], "isError": False}
        return Reply(200, json.dumps({"jsonrpc": "2.0", "id": 1, "result": result}).encode())

    def token(self, form) -> Reply:
        self.form = form
        if form["grant_type"] == "refresh_token" and form["refresh_token"] != self.refresh:
            return Reply(400, b'{"error": "invalid_grant"}')
        self.renewed += 1
        answer = {"access_token": f"access-{self.renewed}", "refresh_token": self.refresh}
        return Reply(200, json.dumps(answer).encode())

    @property
    def refresh(self) -> str:
        return f"refresh-{self.renewed}"

    def list_voices(self, language, gender, **_):
        name, cost = (AVA, 0.5) if gender == "female" else (GUY, 0.5)
        voices = [(name, cost, True), (f"Dear {gender}", 8, True), (f"No {gender}", 0.5, False)]
        code = f"v1:{len(self.calls)}:"
        return {
            "voices": [
                {"name": n, "voice": code + n, "credits_per_character": c, "can_use": ok}
                | {"locale": f"{language}-US", "personality": "Warm"}
                for n, c, ok in voices
            ]
        }

    def get_account_status(self):
        return {"plan": "Login", "credits": {"remaining_credits": self.credits}}

    def multi_voice_to_speech(self, segments, **_):
        assert all(len(part["voice"].split(":")) == 3 for part in segments)
        self.jobs[len(self.jobs) + 1] = [part["text"] for part in segments]
        return {"job_id": len(self.jobs), "status": "PENDING"}

    def get_job_status(self, job_id, **_):
        return {"job_id": job_id, "status": self.status, "message": "bad luck"}

    def get_job_detail(self, job_id):
        base = f"https://cdn.ttsforfree.com/{job_id}"
        lines = enumerate(self.jobs[job_id])
        return {"segments": [{"text": t, "audio_url": f"{base}/{i}.mp3"} for i, t in lines]}

    def list_recent_jobs(self, **_):
        return {"jobs": [{"job_id": number} for number in reversed(self.jobs)]}


@pytest.fixture
def service(monkeypatch) -> Service:
    made = Service()
    monkeypatch.setattr(ttsforfree, "ask_service", made)
    ttsforfree._keep("me", made.refresh)
    return made


def used(data: Path) -> dict[str, int]:
    with closing(open_database(data / "studio.db")) as connection:
        return Store(connection).voice_use()


# --- The sign-in ---


def test_the_owner_signs_in_with_the_browser(service):
    ttsforfree._keep("nobody", "old")
    seen, visitor = [], []

    def browser(address: str) -> None:
        asked = {name: values[0] for name, values in parse_qs(urlsplit(address).query).items()}
        assert asked["code_challenge_method"] == "S256"
        assert urlsplit(asked["redirect_uri"]).hostname == "127.0.0.1"

        def visit() -> None:
            for query in ("code=stolen&state=guess", f"code=good&state={asked['state']}"):
                place = urlsplit(asked["redirect_uri"])
                with closing(HTTPConnection(place.hostname, place.port)) as connection:
                    connection.request("GET", f"{place.path}?{query}")
                    seen.append(connection.getresponse().status)

        visitor.append(threading.Thread(target=visit))
        visitor[0].start()

    sign_in(browser)
    visitor[0].join()
    assert seen == [404, 200]
    assert service.form["code"] == "good"
    assert ttsforfree._saved() == {"client": "me", "refresh": "refresh-1"}


def test_the_sign_in_is_renewed_and_kept(service):
    voices = TTSForFree()
    assert voices.credits() == 2000
    service.renewed += 1  # the service ends the access
    ttsforfree._keep("me", service.refresh)
    assert voices.credits() == 2000


def test_a_sign_in_that_ended_says_what_to_do(service):
    ttsforfree._keep("me", "secret-that-ended")
    with pytest.raises(ServiceError, match="voice login") as caught:
        TTSForFree().credits()
    assert "secret-that-ended" not in str(caught.value)


def test_without_a_sign_in_nothing_is_asked(tmp_path, capsys):
    assert voice_tools.use_voice("use", "ttsforfree", data=tmp_path) == 1
    assert "voice login" in capsys.readouterr().out


def test_signing_out_forgets_everything(service, tmp_path, capsys):
    assert voice_tools.use_voice("logout", data=tmp_path) == 0
    assert voice_tools.use_voice("logout", data=tmp_path) == 0
    assert capsys.readouterr().out.splitlines() == ["Signed out.", "You were not signed in."]


def test_only_the_speech_tools_can_be_used(service):
    assert not {name for name in ttsforfree.TOOLS if "publish" in name or "upload" in name}
    with pytest.raises(ServiceError, match="publish_video"):
        TTSForFree()._ask("publish_video", {})
    assert service.calls == []


# --- Speaking ---


def test_only_natural_voices_of_the_plan_are_offered(service):
    assert [actor.name for actor in TTSForFree().actors("en")] == [AVA, GUY]


def test_the_lines_are_asked_in_one_request_and_only_once(service, tmp_path):
    voices = SavedActors(TTSForFree(), tmp_path)
    files = voices.speak_all(PARTS, "en", tmp_path)
    assert [take.audio.read_bytes() for take in files] == [
        b"sound of /1/0.mp3",
        b"sound of /1/1.mp3",
    ]
    assert used(tmp_path) == {"ttsforfree": 25}

    new = Part("Goodbye.", AVA)
    voices.speak_all([PARTS[0], new, PARTS[1]], "en", tmp_path)
    assert service.jobs == {1: ["Hello there.", "Good evening."], 2: ["Goodbye."]}
    assert not list((tmp_path / "voice").glob("*.job"))


def test_a_lost_answer_is_not_paid_twice(service, tmp_path):
    service.lose_next = True
    with pytest.raises(LostAnswer):
        SavedActors(TTSForFree(), tmp_path).speak_all(PARTS, "en", tmp_path)
    SavedActors(TTSForFree(), tmp_path).speak_all(PARTS, "en", tmp_path)
    assert len(service.jobs) == 1
    assert used(tmp_path) == {"ttsforfree": 25}


def test_a_stop_while_waiting_is_not_paid_twice(service, tmp_path, monkeypatch):
    def stop(*_args):
        raise KeyboardInterrupt

    voices = TTSForFree()
    monkeypatch.setattr(voices, "collect", stop)
    with pytest.raises(KeyboardInterrupt):
        SavedActors(voices, tmp_path).speak_all(PARTS, "en", tmp_path)
    SavedActors(TTSForFree(), tmp_path).speak_all(PARTS, "en", tmp_path)
    assert len(service.jobs) == 1


def test_a_request_that_failed_is_asked_again(service, tmp_path):
    service.status = "ERROR"
    with pytest.raises(JobFailed, match="bad luck"):
        SavedActors(TTSForFree(), tmp_path).speak_all(PARTS, "en", tmp_path)
    service.status = "SUCCESS"
    SavedActors(TTSForFree(), tmp_path).speak_all(PARTS, "en", tmp_path)
    assert len(service.jobs) == 2


def test_too_few_credits_stop_before_asking(service, tmp_path):
    service.credits = 12
    with pytest.raises(VoiceError, match="nothing was sent"):
        SavedActors(TTSForFree(), tmp_path).speak_all(PARTS, "en", tmp_path)
    assert not service.jobs
    assert used(tmp_path) == {}


@pytest.mark.parametrize(
    ("reply", "said"),
    [
        (Reply(429, b""), "10 a day"),
        (Reply(503, b"<html>"), "HTTP 503"),
        (Reply(200, b"<html>"), "no reason given"),
        (Reply(200, b'{"error": {"message": "insufficient_credits"}}'), "insufficient_credits"),
        (
            Reply(200, b'{"result": {"isError": true, "content": [{"text": "Too long"}]}}'),
            "Too long",
        ),
    ],
)
def test_refusals_are_explained(service, reply, said):
    service.error = reply
    with pytest.raises(ServiceError, match=said):
        TTSForFree().credits()


@pytest.mark.parametrize(
    "address",
    ["http://cdn.ttsforfree.com/a", "https://evil.org/a", "https://ttsforfree.com.evil.org/a", ""],
)
def test_audio_comes_only_from_the_service(service, address):
    with pytest.raises(ServiceError, match="does not trust"):
        ttsforfree._download(address)


def test_the_choice_of_service_decides_who_speaks(service, tmp_path):
    save_settings(tmp_path, VoiceSettings("ttsforfree"))
    [company] = ChosenVoice(tmp_path).companies()
    assert [actor.key for actor in company.actors("en")] == ["en-us-avamultilingual", "en-us-guy"]


def test_the_check_speaks_once_and_plays_it(service, tmp_path, capsys, monkeypatch):
    tone = sound.array("h", [0, 9000, 0, -9000] * (sound.RATE // 4))
    sound.join([sound.Clip(tone, ((0.0, 1.0),))], tmp_path / "tone.wav")
    received = (tmp_path / "tone.wav").read_bytes()
    monkeypatch.setattr(ttsforfree, "_download", lambda _: received)
    played = []
    monkeypatch.setattr(voice_tools, "play", lambda audio: played.append(audio.read_bytes()))
    assert voice_tools.use_voice("check", "ttsforfree", data=tmp_path) == 0
    said = capsys.readouterr().out
    assert "Credits left: 2,000" in said and "Everything works" in said
    assert "1.0 seconds" in said
    assert len(service.jobs) == 1
    assert len(played) == 1 and played[0].startswith(b"RIFF")


def test_the_check_explains_a_sound_that_cannot_be_read(service, tmp_path, capsys):
    assert voice_tools.use_voice("check", "ttsforfree", data=tmp_path) == 1
    assert "cannot be read" in capsys.readouterr().out


# --- Who gets which voice ---

FOX = {"id": "fox", "name": "Fox", "who": "An old, slow fox"}
LINES = [
    {"id": "line-1", "spoken": "A fox waits — for the rain."},
    {"id": "line-2", "spoken": "Is it raining yet?", "speaker": "fox"},
]


def make_job(folder: Path, answers=(), lines=LINES, feedback=None, history=(), voice=None):
    attempt = folder / "videos" / "1" / "voice" / "1"
    attempt.mkdir(parents=True, exist_ok=True)
    return SimpleNamespace(
        results={"script": {"lines": lines, "characters": [FOX]}},
        project=SimpleNamespace(language="en", theme=""),
        folder=attempt,
        feedback=feedback,
        history=list(history),
        lessons=["Never pick a sleepy voice"],
        modules=SimpleNamespace(voice=voice or FakeCompany(), claude=FakeClaude(answers)),
    )


def voices(**chosen) -> dict:
    return {"voices": [{"speaker": n, "voice": v, "why": "It fits."} for n, v in chosen.items()]}


def test_the_skill_teaches_how_to_choose():
    assert "Voice first" in skill_rules()


def test_claude_chooses_with_the_skill_and_the_lessons(tmp_path):
    job = make_job(tmp_path, [voices(narrator=1, fox=4)])
    cast = choose_voices(job, CONCEPT, LINES, FakeActors().actors("en"))
    assert [(x["id"], x["voice"]) for x in cast] == [("narrator", "Ann"), ("fox", "Dan")]
    prompt = job.modules.claude.prompts[0]
    assert "Voice first" in prompt and "sleepy voice" in prompt and "An old, slow fox" in prompt
    log = json.loads((job.folder / "skills.json").read_text(encoding="utf-8"))
    assert log[0]["skills"] == ["ttsforfree"] and "Fox: Dan. It fits." in log[0]["delivered"]


def test_a_bad_choice_is_corrected_once(tmp_path):
    job = make_job(tmp_path, [voices(narrator=1, fox=1), voices(narrator=1, fox=3)])
    cast = choose_voices(job, CONCEPT, LINES, FakeActors().actors("en"))
    assert cast[1]["voice"] == "Carl"
    assert "the same voice" in job.modules.claude.prompts[1]

    job = make_job(tmp_path, [voices(narrator=9, fox=1), voices(fox=1)])
    with pytest.raises(BadCast, match="exactly one voice"):
        choose_voices(job, CONCEPT, LINES, FakeActors().actors("en"))


PEOPLE = [
    Actor("Ava (Natural)", "female", "en-US", "en-us-ava"),
    Actor("AvaMultilingual (Natural)", "female", "en-US", "en-us-avamultilingual"),
    Actor("Guy (Natural)", "male", "en-US", "en-us-guy"),
    Actor("Jenny (Natural)", "female", "en-US", "en-us-jenny"),
]


def keep(folder: Path, **narrators) -> None:
    kept = {series: {"narrator": voice} for series, voice in narrators.items()}
    (folder / casting.KEPT).write_text(json.dumps(kept), encoding="utf-8")


def test_a_new_series_never_gets_the_usual_voice(tmp_path):
    job = make_job(tmp_path, [voices(narrator=1)])
    cast = choose_voices(job, CONCEPT, LINES[:1], PEOPLE)
    assert [person["voice"] for person in cast] == ["Guy (Natural)"]
    assert "Ava" not in job.modules.claude.prompts[0]

    job = make_job(tmp_path, [voices(narrator=1)], feedback="I want Ava back")
    assert choose_voices(job, CONCEPT, LINES[:1], PEOPLE)[0]["voice"] == "Ava (Natural)"


def test_a_voice_that_nobody_chose_does_not_stay(tmp_path):
    keep(tmp_path, tiny_stories="Ava (Natural)")  # as the first version saved it
    job = make_job(tmp_path, [voices(narrator=2)])
    assert choose_voices(job, CONCEPT, LINES[:1], PEOPLE)[0]["voice"] == "Jenny (Natural)"


def test_two_series_never_share_a_narrator(tmp_path):
    keep(tmp_path, other={"voice": "en-US-GuyNeural", "key": "en-us-guy"})
    job = make_job(tmp_path, [voices(narrator=1), voices(narrator=2)])
    cast = choose_voices(job, CONCEPT, LINES[:1], PEOPLE)
    assert cast[0]["voice"] == "Jenny (Natural)"
    first, second = job.modules.claude.prompts
    assert "never give them to the narrator: 1" in first
    assert "already tells another series" in second


# --- When a service cannot speak ---


class Unavailable(FakeActors):
    service = "broken"

    def __init__(self, error=None):
        super().__init__()
        self.error = error or VoiceUnavailable("10 a day")

    def actors(self, language):
        raise self.error


def company_of(*people):
    return SimpleNamespace(companies=lambda: [*people])


def test_another_service_speaks_and_the_page_says_why(tmp_path):
    people = FakeActors()
    job = make_job(tmp_path, [voices(narrator=1, fox=4)], voice=company_of(Unavailable(), people))
    result = narrate(job, CONCEPT, tmp_path)
    assert (result["service"], result["instead_of"]) == ("fake", "broken: 10 a day")
    assert len(people.asked) == 2

    with pytest.raises(NarrationError, match="No voice can speak now. broken"):
        narrate(make_job(tmp_path, voice=company_of(Unavailable())), CONCEPT, tmp_path)


def test_a_lost_answer_never_goes_to_another_service(tmp_path):
    people = FakeActors()
    voice = company_of(Unavailable(LostAnswer("no answer")), people)
    with pytest.raises(LostAnswer):
        narrate(make_job(tmp_path, voice=voice), CONCEPT, tmp_path)
    assert not people.asked


def test_a_service_is_only_unavailable_if_nothing_was_paid(service, tmp_path):
    voices = SavedActors(TTSForFree(), tmp_path)
    service.error = Reply(429, b"")
    with pytest.raises(VoiceUnavailable, match="10 a day"):
        voices.actors("en")
    service.error = None
    service.credits = 1
    with pytest.raises(VoiceUnavailable, match="nothing was sent"):
        voices.speak_all(PARTS, "en", tmp_path)
    service.credits = 2000
    service.lose_next = True
    with pytest.raises(LostAnswer):
        voices.speak_all(PARTS, "en", tmp_path)
    service.error = Reply(429, b"")  # the audio of the lost request may exist
    with pytest.raises(ServiceError, match="10 a day"):
        voices.actors("en")


def test_the_same_voice_goes_on_at_another_service(tmp_path):
    keep(tmp_path, tiny_stories={"voice": "Guy (Natural)", "key": "en-us-guy"})
    azure = [Actor("en-US-GuyNeural", "male", "en-US", "en-us-guy")]
    cast = choose_voices(make_job(tmp_path), CONCEPT, LINES[:1], azure)  # without a question
    assert cast[0]["voice"] == "en-US-GuyNeural"


@pytest.mark.parametrize("speed", [0, 10])
def test_exact_times_move_with_the_silence_that_was_cut(speed):
    text, places = prepare([{"id": "line-1", "spoken": "Two feet."}], {})
    said = (Word("Two", 0.5, 0.9), Word("feet", 1.0, 1.4))
    clip = sound.Clip(sound.array("h", bytes(2 * sound.RATE)), ((0.03, 0.9),), 0.4)
    words = heard_words(text, places, Take(Path(), said), clip, 10, speed)
    faster = 1 + speed / 100
    assert words[0]["start"] == pytest.approx(10 + 0.5 / faster - 0.4, abs=0.002)
    assert words[1]["end"] == pytest.approx(10 + min(1.4 / faster - 0.4, 1), abs=0.002)
    assert heard_words(text, places, Take(Path()), clip, 10, speed) is None


def test_the_narrator_keeps_the_voice_and_a_visitor_does_not(tmp_path):
    first = make_job(tmp_path, [voices(narrator=2, fox=4)])
    narrate(first, CONCEPT, tmp_path)
    kept = json.loads((tmp_path / casting.KEPT).read_text(encoding="utf-8"))
    assert kept == {"tiny_stories": {"narrator": {"voice": "Bea", "key": ""}}}

    second = make_job(tmp_path, [voices(narrator=2, fox=3)])
    narrate(second, CONCEPT, tmp_path)
    assert "narrator: Narrator. Tells the story. Now: 2" in second.modules.claude.prompts[0]


def test_the_same_video_keeps_its_voices_until_the_owner_asks(tmp_path):
    first = narrate(make_job(tmp_path, [voices(narrator=1, fox=4)]), CONCEPT, tmp_path)
    again = narrate(make_job(tmp_path, history=[first]), CONCEPT, tmp_path)
    assert [x["voice"] for x in again["cast"]] == ["Ann", "Dan"]

    job = make_job(tmp_path, [voices(narrator=1, fox=3)], feedback="A lighter fox", history=[first])
    assert narrate(job, CONCEPT, tmp_path)["cast"][1]["voice"] == "Carl"
    assert "A lighter fox" in job.modules.claude.prompts[0]


# --- The sound and its times ---


def test_each_line_starts_when_it_is_really_heard(tmp_path):
    (tmp_path / "en.toml").write_text('[names]\nfox = "foks"', encoding="utf-8")
    job = make_job(tmp_path, [voices(narrator=1, fox=4)])
    result = narrate(job, CONCEPT, tmp_path)

    assert [part.text for part in job.modules.voice.people.asked][0].startswith("A foks waits")
    one, two = result["lines"]
    assert (one["speaker"], two["speaker"]) == ("narrator", "fox")
    # Seven pretend words of 0.4 s, then four, without the 0.2 s of silence around each line.
    assert one["start"] == pytest.approx(sound.BEFORE, abs=0.02)
    assert one["end"] == pytest.approx(sound.BEFORE + 2.8, abs=0.03)
    gap = sound.AFTER + sound.PAUSE + sound.BEFORE
    assert two["start"] - one["end"] == pytest.approx(gap, abs=0.03)
    assert result["seconds"] == pytest.approx(two["end"] + sound.AFTER, abs=0.03)

    words = result["words"]
    assert [word["text"] for word in words[:3]] == ["A", "fox", "waits"]
    assert all(a["end"] <= b["start"] + 0.001 for a, b in zip(words, words[1:], strict=False))
    dash = next(word for word in words if word["text"] == "—")
    assert dash["start"] == dash["end"]
    assert result["is_draft"] is False and result["credits_left"] == 1000
    json.dumps(result)


def test_words_do_not_fall_in_a_silence_inside_a_line():
    clip = sound.Clip(sound.array("h", bytes(2 * 4 * sound.RATE)), ((0.0, 1.0), (3.0, 4.0)))
    assert clip.moment(0.25) == pytest.approx(0.5)
    assert clip.moment(0.75) == pytest.approx(3.5)
    assert clip.moment(1) == 4


def test_voices_a_little_too_long_speak_faster_and_no_more(tmp_path):
    def spoken(words: int):
        lines = [{"id": "line-1", "spoken": "word " * words}]
        answers = [voices(narrator=1)]
        return narrate(make_job(tmp_path, answers, lines), CONCEPT, tmp_path)

    result = spoken(26)  # 10.4 seconds, and the longest Tiny Story lasts 10
    assert 0 < result["speed"] <= 12
    assert result["seconds"] <= 10
    with pytest.raises(NarrationError, match="fewer words"):
        spoken(40)


def test_a_line_without_sound_is_refused(tmp_path):
    from shorts_studio.fakes import _tone

    _tone(tmp_path / "silent", 0, 220)
    with pytest.raises(VoiceError, match="without any sound"):
        sound.read_line(tmp_path / "silent")
