"""The official voice, Azure AI Speech, on its free F0 tier.

The key lives in Windows Credential Manager, never in a file. The app cannot see or change the
tier: on F0, Azure refuses requests above the free allowance, and the app stops before that.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

from shorts_studio.modules import Actor, Speech, VoiceError, Word

STANDARD = "en-US-AvaMultilingualNeural"
OMNI = "en-us-ava:DragonHDOmniLatestNeural"
FREE_CHARACTERS = 500_000  # a month, on the F0 tier
KEY_PLACE = ("Shorts Studio", "azure-speech-key")
TICKS_PER_SECOND = 10_000_000
CHILDREN = ("AnaNeural", "MaisieNeural")  # Azure does not say it in its list


@dataclass(frozen=True)
class Answer:
    sound: bytes  # a WAV file
    seconds: float
    words: tuple[Word, ...]


@dataclass(frozen=True)
class Listed:
    """A voice of Azure's list."""

    name: str  # such as en-US-GuyNeural
    locale: str
    gender: str
    styles: tuple[str, ...]


class AzureError(VoiceError):
    """Azure did not speak. The message says why, and never holds the key."""


# --- The key ----------------------------------------------------------------------------------


def save_key(key: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9]{32,128}", key):
        raise AzureError(
            "That does not look like an Azure key, which has only letters and digits. In the"
            " Azure portal, open your Speech resource, click Manage keys and copy KEY 1."
            " Paste with a right click if Ctrl+V does not work"
        )
    try:
        keyring.set_password(*KEY_PLACE, key)
    except KeyringError as error:
        raise AzureError(f"Windows Credential Manager refused the key: {error}") from error


def load_key() -> str:
    try:
        key = keyring.get_password(*KEY_PLACE)
    except KeyringError as error:
        raise AzureError(f"Windows Credential Manager cannot be read: {error}") from error
    if not key:
        raise AzureError("No Azure key is saved. Run: shorts-studio voice key")
    return key


def forget_key() -> bool:
    try:
        keyring.delete_password(*KEY_PLACE)
    except PasswordDeleteError:
        return False
    except KeyringError as error:
        raise AzureError(f"Windows Credential Manager cannot be changed: {error}") from error
    return True


# --- The voice --------------------------------------------------------------------------------


def _package():
    try:
        # Loaded only when needed: on Windows it fails without Microsoft's Visual C++ files.
        import azure.cognitiveservices.speech as sdk
    except (ImportError, OSError) as error:
        raise AzureError(
            "Microsoft's speech package cannot start. Install the Visual C++ files, then try"
            f" again: winget install --id Microsoft.VCRedist.2015+.x64 --exact ({error})"
        ) from error
    return sdk


def ask_voices(key: str, region: str) -> list[Listed]:
    """Calls Azure for its list of voices, which is free. Tests always replace it."""
    sdk = _package()
    config = sdk.SpeechConfig(subscription=key, region=region)
    synthesizer = sdk.SpeechSynthesizer(speech_config=config, audio_config=None)
    result = synthesizer.get_voices_async().get()
    if result.reason != sdk.ResultReason.VoicesListRetrieved:
        details = (result.error_details or "").replace(key, "[key]")[:300]
        raise AzureError(f"Azure did not give its list of voices ({details or 'no reason given'})")
    return [
        Listed(voice.short_name, voice.locale, voice.gender.name.lower(), tuple(voice.style_list))
        for voice in result.voices
        if voice.voice_type == sdk.SynthesisVoiceType.OnlineNeural
        and voice.status == sdk.SynthesisVoiceStatus.GeneralAvailability
    ]


def ask_azure(ssml: str, key: str, region: str) -> Answer:
    """Calls Azure for speech. Tests always replace it."""
    sdk = _package()
    config = sdk.SpeechConfig(subscription=key, region=region)
    config.set_speech_synthesis_output_format(sdk.SpeechSynthesisOutputFormat.Riff48Khz16BitMonoPcm)
    words = []

    def heard(event) -> None:
        if event.boundary_type == sdk.SpeechSynthesisBoundaryType.Word:
            start = event.audio_offset / TICKS_PER_SECOND
            end = start + event.duration.total_seconds()
            words.append(Word(event.text, round(start, 3), round(end, 3)))

    # Without `audio_config=None` it would also play through the speakers.
    synthesizer = sdk.SpeechSynthesizer(speech_config=config, audio_config=None)
    synthesizer.synthesis_word_boundary.connect(heard)
    result = synthesizer.speak_ssml_async(ssml).get()
    if result.reason != sdk.ResultReason.SynthesizingAudioCompleted:
        details = result.cancellation_details
        raise AzureError(explain(details.error_code.name, details.error_details or "", key))
    seconds = round(result.audio_duration.total_seconds(), 3)
    return Answer(result.audio_data, seconds, tuple(words))


def explain(code: str, details: str, key: str) -> str:
    reasons = {
        "AuthenticationFailure": "Azure refused the key. Check that the key and the location"
        " belong to the same resource, then run: shorts-studio voice key",
        "Forbidden": "Azure refused the request. The free allowance of this month may be used up",
        "TooManyRequests": "Azure is receiving too many requests, or the free allowance of this"
        " month is used up. Wait a minute and try again",
        "BadRequest": "Azure did not accept the request. This voice may not exist in this"
        " location or on the free tier",
        "ConnectionFailure": "Azure cannot be reached. Check the internet connection and the"
        " location",
    }
    reason = reasons.get(code, "Azure could not make the audio")
    return f"{reason} ({code}: {details.replace(key, '[key]')[:300]})"


def actors(language: str, region: str) -> list[Actor]:
    """The standard voices of a language. HD and turbo voices have other limits."""
    found = []
    for voice in ask_voices(load_key(), region):
        plain = voice.name.endswith("Neural") and "Turbo" not in voice.name
        if not plain or not voice.locale.lower().startswith(f"{language.lower()}-"):
            continue
        about = [voice.locale]
        if voice.name.endswith(CHILDREN):
            about.append("a child")
        about += [style for style in voice.styles if style]
        key = voice.name.removesuffix("Neural").lower()
        found.append(Actor(voice.name, voice.gender, ", ".join(about), key))
    if not found:
        raise AzureError(f"Azure offers no standard voice for this language: {language}")
    return found


class AzureVoice:
    service = "azure"
    is_draft = False
    monthly_limit = FREE_CHARACTERS

    def __init__(self, region: str, voice: str = STANDARD, ask: Callable | None = None):
        self.voice = voice
        self._region = region
        self._ask = ask

    def billed(self, text: str, speed: int = 0) -> int:
        """Azure counts the text and the markup, but not the <speak> and <voice> tags."""
        return len(self._body(text, speed))

    def speak(self, text: str, audio: Path, speed: int = 0) -> Speech:
        ssml = (
            '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="en-US">'
            f"<voice name={quoteattr(self.voice)}>{self._body(text, speed)}</voice></speak>"
        )
        answer = (self._ask or ask_azure)(ssml, load_key(), self._region)
        if not answer.sound or not answer.words:
            raise AzureError("Azure gave no sound or no word timings. Try again")
        audio.write_bytes(answer.sound)
        return Speech(audio, answer.words, answer.seconds, self.service, self.voice, self.is_draft)

    def _body(self, text: str, speed: int) -> str:
        if not speed:
            return escape(text)
        if "DragonHD" in self.voice:
            raise AzureError(
                "The narration is too long, and this HD voice cannot speak faster. Ask for a"
                " shorter script, or use the standard voice"
            )
        return f'<prosody rate="{speed:+d}%">{escape(text)}</prosody>'
