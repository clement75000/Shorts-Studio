"""The real voices, and the folder that keeps what they already said.

The draft voice is free but unofficial, so it is for tests by ear and never for a published video.
The official one is in `azure_voice.py`. See section 6 of the technical plan.
"""

import hashlib
import json
import logging
import os
import shutil
from contextlib import closing
from dataclasses import asdict, dataclass
from pathlib import Path

import edge_tts

from shorts_studio.azure_voice import OMNI, STANDARD, AzureVoice
from shorts_studio.database import open_database
from shorts_studio.modules import Speech, Voice, VoiceError, Word
from shorts_studio.store import Store

log = logging.getLogger(__name__)

TICKS_PER_SECOND = 10_000_000
EDGE_BYTES_PER_SECOND = 48_000 / 8  # edge-tts always gives MP3 at 48 kbit/s


class EdgeVoice:
    """Drafts, with the voice service of the Microsoft Edge browser."""

    service = "edge-tts"
    is_draft = True
    monthly_limit = None

    def __init__(self, voice: str = STANDARD):
        self.voice = voice

    def billed(self, text: str, speed: int = 0) -> int:
        return len(text)

    def speak(self, text: str, audio: Path, speed: int = 0) -> Speech:
        sound, words = b"", []
        try:
            request = edge_tts.Communicate(
                text, self.voice, rate=f"{speed:+d}%", boundary="WordBoundary"
            )
            for piece in request.stream_sync():
                if piece["type"] == "audio":
                    sound += piece["data"]
                elif piece["type"] == "WordBoundary":
                    start = piece["offset"] / TICKS_PER_SECOND
                    end = start + piece["duration"] / TICKS_PER_SECOND
                    words.append(Word(piece["text"], round(start, 3), round(end, 3)))
        except Exception as error:  # the package passes on many kinds of network errors
            raise VoiceError(
                "The draft voice did not answer. It is an unofficial service, so this can happen;"
                f" try again later ({type(error).__name__}: {error})"
            ) from error
        if not sound or not words:
            raise VoiceError("The draft voice gave no sound or no word timings. Try again")
        audio.write_bytes(sound)
        seconds = round(len(sound) / EDGE_BYTES_PER_SECOND, 3)
        return Speech(audio, tuple(words), seconds, self.service, self.voice, self.is_draft)


class SavedVoice:
    """Keeps every audio, so that the same text is never sent to a voice twice.

    It also counts the characters that were really sent, for the monthly limits.
    """

    def __init__(self, voice: Voice, data: Path, reuse: bool = True):
        self._voice = voice
        self._reuse = reuse
        self._folder = data / "voice"
        self._database = data / "studio.db"
        self.service, self.voice, self.is_draft = voice.service, voice.voice, voice.is_draft

    def speak(self, text: str, audio: Path, speed: int = 0) -> Speech:
        what = json.dumps([self.service, self.voice, speed, text])
        name = hashlib.sha256(what.encode()).hexdigest()
        saved, details = self._folder / f"{name}.audio", self._folder / f"{name}.json"
        speech = self._saved(saved, details) if self._reuse else None
        if speech is None:
            self._folder.mkdir(parents=True, exist_ok=True)
            with closing(open_database(self._database)) as connection:
                store, characters = Store(connection), self._voice.billed(text, speed)
                self._check_limit(store.voice_use().get(self.service, 0) + characters)
                # Counted before asking: the service counts even if the answer gets lost.
                store.add_voice_use(self.service, self.voice, characters)
            new = saved.with_suffix(".new")
            speech = self._voice.speak(text, new, speed)
            os.replace(new, saved)
            kept = asdict(speech) | {"audio": ""}
            details.write_text(json.dumps(kept), encoding="utf-8")
        shutil.copyfile(saved, audio)
        return Speech(audio, *_after_audio(speech))

    def _check_limit(self, characters: int) -> None:
        limit = self._voice.monthly_limit
        if limit is not None and characters > limit:
            raise VoiceError(
                f"This would pass the {limit:,} free characters of this month, so nothing was sent"
            )

    @staticmethod
    def _saved(saved: Path, details: Path) -> Speech | None:
        try:
            values = json.loads(details.read_text(encoding="utf-8"))
            words = tuple(Word(**word) for word in values.pop("words"))
            return Speech(**values, words=words) if saved.is_file() else None
        except OSError, ValueError, TypeError, KeyError:
            return None  # never saved, or damaged: ask the voice


def _after_audio(speech: Speech) -> tuple:
    return speech.words, speech.seconds, speech.service, speech.voice, speech.is_draft


# --- Which voice is in use --------------------------------------------------------------------

CHOICES = ("draft", "azure", "azure-omni")


@dataclass(frozen=True)
class VoiceSettings:
    use: str = "draft"
    region: str = "francecentral"


def load_settings(data: Path) -> VoiceSettings:
    path = data / "voice-settings.json"
    try:
        settings = VoiceSettings(**json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return VoiceSettings()
    except (ValueError, TypeError) as error:
        raise VoiceError(f"{path} is damaged. Delete it, then choose the voice again") from error
    if settings.use not in CHOICES:
        raise VoiceError(f"{path} names an unknown voice: {settings.use}")
    return settings


def save_settings(data: Path, settings: VoiceSettings) -> None:
    data.mkdir(parents=True, exist_ok=True)
    text = json.dumps(asdict(settings), indent=2)
    (data / "voice-settings.json").write_text(text, encoding="utf-8")


class ChosenVoice:
    """The voice named in the settings, read each time, so no restart is needed."""

    def __init__(self, data: Path):
        self._data = data

    def speak(self, text: str, audio: Path, speed: int = 0) -> Speech:
        settings = load_settings(self._data)
        voices = {
            "draft": EdgeVoice(),
            "azure": AzureVoice(settings.region, STANDARD),
            "azure-omni": AzureVoice(settings.region, OMNI),
        }
        return SavedVoice(voices[settings.use], self._data).speak(text, audio, speed)
