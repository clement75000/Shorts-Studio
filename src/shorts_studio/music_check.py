"""Fits a piece of music to a video, and measures it.

Neither the app nor Claude can hear. These numbers find what is broken, what stops too early and
what would fight with the voice. They never say that a piece is beautiful: the owner judges that.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from shorts_studio.effects import RATE, Sound, band, read, speech, write
from shorts_studio.modules import MusicError

BLOCK = RATE // 20
QUIET = 0.01  # of the loudest moment: 40 dB under it
FADE_OUT = 1.5  # seconds, when the music goes on after the pictures
LONGEST_HOLE = 0.8
VOICE = (300, 3400)  # Hz: where words are understood


@dataclass(frozen=True)
class Fitted:
    audio: Path
    points: float  # fewer is better
    notes: list[str] = field(default_factory=list)  # what was found, for the owner


def fit(
    piece: Path, seconds: float, words: Sequence[Mapping[str, Any]], made: Path, trim: bool
) -> Fitted:
    """Writes the piece with the length of the video. `trim` removes a silence at its start.

    Raises MusicError if there is nothing to hear.
    """
    sound = read(piece)
    loud = _blocks(sound)
    peak = loud.max(initial=0)
    if not np.isfinite(sound).all() or not peak >= 0.01:
        raise MusicError("The piece is silent or broken")
    heard = np.flatnonzero(loud > peak * QUIET)
    if trim:
        sound = sound[heard[0] * BLOCK :]
        heard = heard - heard[0]
    points, notes = 0.0, []
    end = (heard[-1] + 1) * BLOCK / RATE
    if end > seconds + 0.1:
        points += 0.5
        notes.append("It is longer than the video, so it fades out")
        sound = _fade(sound, round(seconds * RATE))
    elif end < seconds - FADE_OUT:
        points += 4 * (seconds - end)
        notes.append(f"It stops {seconds - end:.1f} seconds before the video")
    inside = heard[heard * BLOCK / RATE < seconds]
    hole = np.diff(inside).max(initial=1) * BLOCK / RATE
    if hole > LONGEST_HOLE:
        points += 2 * hole
        notes.append(f"It has a silence of {hole:.1f} seconds")
    if np.mean(np.abs(sound) > 0.999 * np.abs(sound).max()) > 0.0005:
        points += 5
        notes.append("It is distorted")
    count = round(seconds * RATE)
    sound = np.pad(sound[:count], ((0, max(0, count - len(sound))), (0, 0)))
    points += _fights_with_the_voice(sound, words)
    write(made, sound)
    return Fitted(made, round(float(points), 2), notes)


def _blocks(sound: Sound) -> Sound:
    whole = len(sound) // BLOCK * BLOCK
    return np.abs(sound[:whole]).reshape(-1, BLOCK * 2).max(axis=1, initial=0)


def _fade(sound: Sound, count: int) -> Sound:
    sound = sound[:count].copy()
    length = min(len(sound), round(FADE_OUT * RATE))
    sound[-length:] *= np.cos(np.linspace(0, np.pi / 2, length))[:, None]
    return sound


def _fights_with_the_voice(sound: Sound, words: Sequence[Mapping[str, Any]]) -> float:
    """How much of the music is where the voice is, while someone speaks: from 0 to 1."""
    parts = [sound[round(a * RATE) : round(b * RATE)].mean(axis=1) for a, b in speech(words)]
    spoken = np.concatenate(parts) if parts else np.zeros(0)
    power = np.sum(spoken**2)
    return float(np.sum(band(spoken, *VOICE) ** 2) / power) if power > 1e-6 else 0.0
