"""The real voices, and the folder that keeps what they already said.

For now there is only the draft voice. It is free but unofficial, so it is for tests by ear and
never for a published video. See section 6 of the technical plan.
"""

import hashlib
import json
import logging
import os
import shutil
from contextlib import closing
from dataclasses import asdict
from pathlib import Path

import edge_tts

from shorts_studio.database import open_database
from shorts_studio.modules import Speech, Voice, Word
from shorts_studio.store import Store

log = logging.getLogger(__name__)

DEFAULT_VOICE = "en-US-AvaMultilingualNeural"
TICKS_PER_SECOND = 10_000_000
EDGE_BYTES_PER_SECOND = 48_000 / 8  # edge-tts always gives MP3 at 48 kbit/s


class VoiceError(Exception):
    """The voice could not speak. The message says why."""


class EdgeVoice:
    """Drafts, with the voice service of the Microsoft Edge browser."""

    service = "edge-tts"
    is_draft = True

    def __init__(self, voice: str = DEFAULT_VOICE):
        self.voice = voice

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

    def __init__(self, voice: Voice, data: Path):
        self._voice = voice
        self._folder = data / "voice"
        self._database = data / "studio.db"
        self.service, self.voice, self.is_draft = voice.service, voice.voice, voice.is_draft

    def speak(self, text: str, audio: Path, speed: int = 0) -> Speech:
        what = json.dumps([self.service, self.voice, speed, text])
        name = hashlib.sha256(what.encode()).hexdigest()
        saved, details = self._folder / f"{name}.audio", self._folder / f"{name}.json"
        speech = self._saved(saved, details)
        if speech is None:
            self._folder.mkdir(parents=True, exist_ok=True)
            with closing(open_database(self._database)) as connection:
                # Counted before asking: the service counts even if the answer gets lost.
                Store(connection).add_voice_use(self.service, self.voice, len(text))
            new = saved.with_suffix(".new")
            speech = self._voice.speak(text, new, speed)
            os.replace(new, saved)
            kept = asdict(speech) | {"audio": ""}
            details.write_text(json.dumps(kept), encoding="utf-8")
        shutil.copyfile(saved, audio)
        return Speech(audio, *_after_audio(speech))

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
