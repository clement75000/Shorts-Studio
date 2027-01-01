"""The real voices, and the folder that keeps what they already said.

The draft voice is free but unofficial, so it is for tests by ear and never for a published video.
The official one is in `azure_voice.py`. See section 6 of the technical plan.
"""

import hashlib
import json
import logging
import os
import shutil
import time
from collections.abc import Sequence
from contextlib import closing
from dataclasses import asdict, dataclass
from pathlib import Path

import edge_tts

from shorts_studio import azure_voice
from shorts_studio.azure_voice import STANDARD, AzureVoice
from shorts_studio.database import open_database
from shorts_studio.modules import (
    Actor,
    Part,
    Speech,
    Take,
    Voice,
    VoiceActors,
    VoiceError,
    VoiceUnavailable,
    Word,
)
from shorts_studio.store import Store
from shorts_studio.ttsforfree import JobFailed, LostAnswer, TTSForFree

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


class SavedActors:
    """Keeps each line, so that only new ones are asked and paid.

    The number of a request is written down at once. If the app stops, the next try collects the
    audio of that request instead of paying for another one.
    """

    def __init__(self, service: TTSForFree, data: Path):
        self._service = service
        self._folder = data / "voice"
        self._database = data / "studio.db"
        self.service, self.is_draft = service.service, service.is_draft

    def actors(self, language: str) -> list[Actor]:
        try:
            return self._service.actors(language)
        except VoiceError as error:
            if self._waits_for_audio():
                raise  # another service would speak again what may be paid already
            raise VoiceUnavailable(str(error)) from error

    def _waits_for_audio(self) -> bool:
        notes = self._folder.glob("*.job")
        return any(time.time() - note.stat().st_mtime <= OLDEST_JOB for note in notes)

    def credits(self) -> float | None:
        try:
            return self._service.credits()
        except VoiceError as error:
            log.warning("The credits left are not known: %s", error)
            return None

    def speak_all(self, parts: Sequence[Part], language: str, folder: Path) -> list[Take]:
        self._folder.mkdir(parents=True, exist_ok=True)
        saved = {part: self._folder / f"{self._name(part)}.audio" for part in parts}
        if missing := [part for part, path in saved.items() if not path.is_file()]:
            for part, sound in zip(missing, self._ask(missing, language), strict=True):
                new = saved[part].with_suffix(".new")
                new.write_bytes(sound)
                os.replace(new, saved[part])
        copies = []
        for number, part in enumerate(parts, 1):
            copies.append(Take(folder / f"part-{number:02}.audio"))
            shutil.copyfile(saved[part], copies[-1].audio)
        return copies

    def _name(self, *parts: Part) -> str:
        what = json.dumps([self.service, *([part.actor, part.text] for part in parts)])
        return hashlib.sha256(what.encode()).hexdigest()

    def _ask(self, parts: Sequence[Part], language: str) -> list[bytes]:
        note = self._folder / f"{self._name(*parts)}.job"
        job = self._earlier_job(note, parts)
        if job is None:
            note.unlink(missing_ok=True)  # the service does not know that request
            try:
                left, cost = self._service.credits(), self._service.cost(parts)
            except VoiceError as error:
                raise VoiceUnavailable(str(error)) from error
            if left is not None and cost > left:
                raise VoiceUnavailable(
                    f"These lines need about {cost:,.0f} credits of TTSForFree, and {left:,.0f} are"
                    " left on your account, so nothing was sent"
                )
            with closing(open_database(self._database)) as connection:
                store = Store(connection)  # counted before asking, as the answer may get lost
                for part in parts:
                    store.add_voice_use(self.service, part.actor, len(part.text))
            _write_job(note, None)
            try:
                job = self._service.start(parts, language)
            except LostAnswer:
                raise  # the note stays: the next try looks for this request
            except VoiceError as error:  # refused, so nothing was made
                note.unlink()
                raise VoiceUnavailable(str(error)) from error
            _write_job(note, job)
        try:
            sounds = self._service.collect(job, len(parts))
        except JobFailed:
            note.unlink()
            raise
        note.unlink()
        return sounds

    def _earlier_job(self, note: Path, parts: Sequence[Part]) -> int | None:
        try:
            saved = json.loads(note.read_text(encoding="utf-8"))
            if time.time() - saved["at"] > OLDEST_JOB:
                return None
            return saved["job"] or self._service.find(parts)
        except OSError, ValueError, TypeError, KeyError:
            return None  # never asked


OLDEST_JOB = 24 * 3600  # seconds; the service deletes its files after some time


def _write_job(note: Path, job: int | None) -> None:
    new = note.with_suffix(".job-new")
    new.write_text(json.dumps({"job": job, "at": time.time()}), encoding="utf-8")
    os.replace(new, note)


class AzureActors:
    """Azure's standard voices, one for each speaker. It tells when each word is said."""

    service, is_draft = AzureVoice.service, AzureVoice.is_draft

    def __init__(self, region: str, data: Path):
        self._region = region
        self._data = data

    def actors(self, language: str) -> list[Actor]:
        try:
            return azure_voice.actors(language, self._region)
        except VoiceError as error:
            raise VoiceUnavailable(str(error)) from error

    def credits(self) -> float | None:
        return None

    def speak_all(self, parts: Sequence[Part], language: str, folder: Path) -> list[Take]:
        takes = []
        for number, part in enumerate(parts, 1):
            voice = SavedVoice(AzureVoice(self._region, part.actor), self._data)
            speech = voice.speak(part.text, folder / f"part-{number:02}.audio")
            takes.append(Take(speech.audio, speech.words))
        return takes


# --- Which voice is in use --------------------------------------------------------------------

AUTO = "auto"  # TTSForFree, or Azure if it cannot speak
CHOICES = (AUTO, TTSForFree.service, AzureVoice.service, "draft")
# In the first version, one voice was the same for every video. Claude chooses since the second.
VERSION = 2
FIRST_CHOICES = ("draft", "azure", "azure-omni", "ttsforfree")


@dataclass(frozen=True)
class VoiceSettings:
    use: str = AUTO
    region: str = "francecentral"


def load_settings(data: Path) -> VoiceSettings:
    path = data / "voice-settings.json"
    try:
        values = json.loads(path.read_text(encoding="utf-8"))
        version = values.pop("version", 1)
        settings = VoiceSettings(**values)
    except FileNotFoundError:
        return VoiceSettings()
    except (ValueError, TypeError, AttributeError) as error:
        raise VoiceError(f"{path} is damaged. Delete it, then choose the voice again") from error
    if settings.use not in (CHOICES if version == VERSION else FIRST_CHOICES):
        raise VoiceError(f"{path} names an unknown voice: {settings.use}")
    return settings if version == VERSION else VoiceSettings(AUTO, settings.region)


def save_settings(data: Path, settings: VoiceSettings) -> None:
    data.mkdir(parents=True, exist_ok=True)
    text = json.dumps(asdict(settings) | {"version": VERSION}, indent=2)
    (data / "voice-settings.json").write_text(text, encoding="utf-8")


class ChosenVoice:
    """The voices named in the settings, read each time, so no restart is needed."""

    def __init__(self, data: Path):
        self._data = data

    def companies(self) -> list[VoiceActors]:
        """The services that may play this video, the best first. None for a draft."""
        settings = load_settings(self._data)
        found: list[VoiceActors] = []
        if settings.use in (AUTO, TTSForFree.service):
            found.append(SavedActors(TTSForFree(), self._data))
        if settings.use in (AUTO, AzureVoice.service):
            found.append(AzureActors(settings.region, self._data))
        return found

    def speak(self, text: str, audio: Path, speed: int = 0) -> Speech:
        """The draft voice, which only has a narrator."""
        return SavedVoice(EdgeVoice(), self._data).speak(text, audio, speed)
