import json
from contextlib import closing
from pathlib import Path
from xml.etree import ElementTree

import pytest

from shorts_studio import azure_voice, voice_tools
from shorts_studio.azure_voice import (
    OMNI,
    Answer,
    AzureError,
    AzureVoice,
    Listed,
    explain,
    load_key,
    save_key,
)
from shorts_studio.cli import main
from shorts_studio.database import open_database
from shorts_studio.fakes import FakeVoice
from shorts_studio.modules import Part, VoiceError, VoiceUnavailable, Word
from shorts_studio.store import Store
from shorts_studio.voices import (
    CHOICES,
    AzureActors,
    ChosenVoice,
    SavedVoice,
    VoiceSettings,
    load_settings,
    save_settings,
)

KEY = "a1B2" * 21


@pytest.fixture
def azure(monkeypatch) -> list:
    """A pretend Azure that says each word in half a second. Returns what it was asked."""
    asked = []

    def ask(ssml: str, key: str, region: str) -> Answer:
        asked.append((ssml, key, region))
        said = "".join(ElementTree.fromstring(ssml).itertext()).split()  # noqa: S314 - our text
        words = tuple(Word(word, i / 2, i / 2 + 0.4) for i, word in enumerate(said))
        return Answer(b"RIFF", len(said) / 2, words)

    monkeypatch.setattr(azure_voice, "ask_azure", ask)
    save_key(KEY)
    return asked


def add_use(data: Path, characters: int) -> None:
    with closing(open_database(data / "studio.db")) as connection:
        Store(connection).add_voice_use("azure", "x", characters)


# --- The key ---


@pytest.mark.parametrize("key", ["", "short", "\x16", "a" * 31, "https://example.org/" + "a" * 40])
def test_something_that_is_not_a_key_is_refused(key):
    with pytest.raises(AzureError, match="Manage keys"):
        save_key(key)


def test_without_a_key_the_owner_is_told_what_to_do(tmp_path):
    with pytest.raises(AzureError, match="voice key"):
        AzureVoice("francecentral").speak("Rome", tmp_path / "a")


def test_the_key_never_appears_in_an_error():
    message = explain("AuthenticationFailure", f"bad key {KEY}", KEY)
    assert KEY not in message
    assert "[key]" in message


def test_the_key_is_saved_outside_the_files(tmp_path, capsys):
    voice_tools.save_key(tmp_path, lambda _: "France Central", lambda _: f" {KEY}\n")
    assert load_key() == KEY
    assert load_settings(tmp_path).region == "francecentral"
    assert KEY not in capsys.readouterr().out
    assert all(KEY not in path.read_text() for path in tmp_path.rglob("*") if path.is_file())


# --- The voice ---


def test_azure_gets_the_text_as_safe_markup(azure, tmp_path):
    speech = AzureVoice("francecentral").speak('Rome & <b> "you"', tmp_path / "a")
    ssml, key, region = azure[0]
    voice = ElementTree.fromstring(ssml)[0]  # noqa: S314 - our text
    assert voice.text == 'Rome & <b> "you"'
    assert voice.get("name") == "en-US-AvaMultilingualNeural"
    assert (key, region) == (KEY, "francecentral")
    assert (speech.service, speech.is_draft) == ("azure", False)


def test_a_faster_voice_is_asked_with_markup_that_is_counted(azure, tmp_path):
    voice = AzureVoice("francecentral")
    voice.speak("Rome", tmp_path / "a", 5)
    assert '<prosody rate="+5%">Rome</prosody>' in azure[0][0]
    assert voice.billed("Rome") == 4
    assert voice.billed("Rome", 5) == len('<prosody rate="+5%">Rome</prosody>')


def test_an_hd_voice_cannot_be_sped_up(azure, tmp_path):
    with pytest.raises(AzureError, match="cannot speak faster"):
        AzureVoice("francecentral", OMNI).speak("Rome", tmp_path / "a", 5)
    assert azure == []


def test_nothing_is_sent_past_the_free_characters(azure, tmp_path):
    add_use(tmp_path, 499_990)
    voice = SavedVoice(AzureVoice("francecentral"), tmp_path)
    voice.speak("0123456789", tmp_path / "a")  # exactly the last free ones
    with pytest.raises(VoiceError, match="nothing was sent"):
        voice.speak("x", tmp_path / "a")
    assert len(azure) == 1
    voice.speak("0123456789", tmp_path / "a")  # already saved, so still allowed


# --- The choice ---


def test_the_choice_is_read_each_time(tmp_path):
    voice, services = ChosenVoice(tmp_path), {}
    for use in CHOICES:
        save_settings(tmp_path, VoiceSettings(use))
        services[use] = [company.service for company in voice.companies()]
    both = ["ttsforfree", "azure"]
    assert services == {"auto": both, "ttsforfree": both[:1], "azure": both[1:], "draft": []}


def test_claude_chooses_by_default_and_after_the_first_version(tmp_path):
    assert load_settings(tmp_path).use == "auto"
    for use in ("draft", "azure", "azure-omni", "ttsforfree"):
        old = json.dumps({"use": use, "region": "westeurope"})
        (tmp_path / "voice-settings.json").write_text(old)
        assert load_settings(tmp_path) == VoiceSettings("auto", "westeurope")
    save_settings(tmp_path, VoiceSettings("azure"))
    assert load_settings(tmp_path).use == "azure"  # chosen since then


# --- Many voices ---


def listed(name: str, *styles: str, gender="male") -> Listed:
    return Listed(name, name[:5], gender, styles)


@pytest.fixture
def voices(monkeypatch) -> list[Listed]:
    found = [
        listed("en-US-AvaMultilingualNeural", gender="female"),
        listed("en-US-GuyNeural", "newscast"),
        listed("en-GB-MaisieNeural", gender="female"),
        listed("en-US-AndrewTurboMultilingualNeural"),
        listed("en-US-Andrew:DragonHDLatest"),
        listed("fr-FR-HenriNeural"),
    ]
    monkeypatch.setattr(azure_voice, "ask_voices", lambda key, region: found)
    return found


def test_only_standard_voices_of_the_language_are_offered(azure, voices, tmp_path):
    offered = AzureActors("francecentral", tmp_path).actors("en")
    assert [(a.key, a.about) for a in offered] == [
        ("en-us-avamultilingual", "en-US"),
        ("en-us-guy", "en-US, newscast"),
        ("en-gb-maisie", "en-GB, a child"),
    ]


def test_each_line_has_its_voice_and_the_times_of_its_words(azure, tmp_path):
    people = AzureActors("francecentral", tmp_path)
    parts = [Part("Two feet.", "en-US-GuyNeural"), Part("Whose?", "en-GB-MaisieNeural")]
    takes = people.speak_all(parts, "en", tmp_path)
    people.speak_all(parts, "en", tmp_path)
    assert len(azure) == 2  # the second time, nothing is asked
    assert [word.text for word in takes[0].words] == ["Two", "feet."]
    assert 'name="en-GB-MaisieNeural"' in azure[1][0]


def test_without_a_key_another_service_may_speak(tmp_path):
    with pytest.raises(VoiceUnavailable, match="voice key"):
        AzureActors("francecentral", tmp_path).actors("en")


@pytest.mark.parametrize("text", ["{", "[]", '{"use": "other"}', '{"wrong": 1}'])
def test_damaged_settings_are_explained(tmp_path, text):
    (tmp_path / "voice-settings.json").write_text(text)
    with pytest.raises(VoiceError, match="voice-settings.json"):
        load_settings(tmp_path)


def test_azure_cannot_be_chosen_without_a_key(tmp_path, capsys):
    assert voice_tools.use_voice("use", "azure", data=tmp_path) == 1
    assert "voice key" in capsys.readouterr().out
    assert load_settings(tmp_path).use == "auto"


# --- The commands ---


def test_the_check_really_asks_azure_each_time(azure, tmp_path, capsys):
    assert voice_tools.use_voice("check", data=tmp_path) == 0
    assert voice_tools.use_voice("check", data=tmp_path) == 0
    assert len(azure) == 2
    assert "44 of 500,000" in capsys.readouterr().out
    assert (tmp_path / "voice-check.wav").exists()  # to hear it again


def add_script(data: Path) -> None:
    with closing(open_database(data / "studio.db")) as connection:
        store = Store(connection)
        video = store.create_project("last_60_seconds", "Curtain", ["script", "voice"])
        attempt = store.start(video, "script")
        store.finish(attempt, {"lines": [{"id": "line-1", "spoken": "Two feet."}]})
        store.approve(video, "script", attempt)


def test_the_comparison_reads_the_same_script_with_each_voice(azure, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(voice_tools, "EdgeVoice", FakeVoice)
    monkeypatch.setattr(voice_tools.os, "startfile", lambda _: None, raising=False)
    add_script(tmp_path)
    assert voice_tools.use_voice("compare", data=tmp_path) == 0
    out = capsys.readouterr().out
    assert out.count("word timings match the script") == 3
    assert len(list((tmp_path / "voice-comparison").iterdir())) == 3
    assert [OMNI in ssml for ssml, *_ in azure] == [False, True]


def test_a_voice_that_fails_does_not_stop_the_comparison(azure, tmp_path, monkeypatch, capsys):
    pretend = azure_voice.ask_azure

    def ask(ssml, key, region):
        if OMNI in ssml:
            raise AzureError("not on the free tier")
        return pretend(ssml, key, region)

    monkeypatch.setattr(azure_voice, "ask_azure", ask)
    monkeypatch.setattr(voice_tools, "EdgeVoice", FakeVoice)
    monkeypatch.setattr(voice_tools.os, "startfile", lambda _: None, raising=False)
    add_script(tmp_path)
    assert voice_tools.use_voice("compare", data=tmp_path) == 1
    out = capsys.readouterr().out
    assert "3 azure omni.wav: failed. not on the free tier" in out
    assert "2 azure standard.wav: 1.0 seconds" in out


def test_there_must_be_a_script_to_compare(tmp_path, capsys):
    assert voice_tools.use_voice("compare", data=tmp_path) == 1
    assert "no script" in capsys.readouterr().out


def test_a_voice_name_is_only_for_use():
    with pytest.raises(SystemExit):
        main(["voice", "check", "azure"])


def test_microsofts_package_starts_and_has_what_the_app_uses():
    import azure.cognitiveservices.speech as sdk

    config = sdk.SpeechConfig(subscription=KEY, region="francecentral")
    config.set_speech_synthesis_output_format(sdk.SpeechSynthesisOutputFormat.Riff48Khz16BitMonoPcm)
    synthesizer = sdk.SpeechSynthesizer(speech_config=config, audio_config=None)
    assert synthesizer.synthesis_word_boundary
    assert sdk.SpeechSynthesisBoundaryType.Word
    assert synthesizer.get_voices_async and sdk.ResultReason.VoicesListRetrieved
    assert sdk.SynthesisVoiceType.OnlineNeural and sdk.SynthesisVoiceStatus.GeneralAvailability
    assert {"short_name", "locale", "gender", "style_list", "voice_type", "status"} <= {
        *dir(sdk.VoiceInfo)
    }
    assert [gender.name for gender in sdk.SynthesisVoiceGender][1:3] == ["Female", "Male"]
    codes = {code.name for code in sdk.CancellationErrorCode}
    assert {"AuthenticationFailure", "Forbidden", "TooManyRequests", "BadRequest"} <= codes
