"""Joins the lines of a narrator and characters into one sound, and measures them.

The service gives one file per line, each with its own silence and loudness, and no word timings.
"""

import subprocess
import wave
from array import array
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import imageio_ffmpeg

from shorts_studio.modules import VoiceError
from shorts_studio.video import NO_PEAKS, gain

RATE = 48_000  # samples a second
PAUSE = 0.35  # seconds between two lines
WINDOW = RATE // 100
QUIET = 0.01  # of the loudest moment; less than this is silence
LONG_SILENCE = 0.15  # seconds; a shorter one belongs to the words
BEFORE, AFTER = 0.03, 0.10  # seconds kept around the words, so that no sound is cut


@dataclass(frozen=True)
class Clip:
    """What is left of a line without the silence around it."""

    samples: array
    spoken: tuple[tuple[float, float], ...]  # moments with a voice, from and to
    cut: float = 0.0  # seconds of silence removed before it

    @property
    def seconds(self) -> float:
        return len(self.samples) / RATE

    def moment(self, part: float) -> float:
        """When this part of the words, from 0 to 1, has been said. Silence does not count."""
        left = part * sum(end - start for start, end in self.spoken)
        for start, end in self.spoken:
            if left <= end - start:
                return start + left
            left -= end - start
        return self.spoken[-1][1]


def read_line(audio: Path, speed: int = 0) -> Clip:
    """A line at the usual loudness, `speed` percent faster, without the silence around it."""
    filters = [f"volume={gain(audio):.2f}dB", NO_PEAKS]
    if speed:
        filters.append(f"atempo={1 + speed / 100:.3f}")
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-i", str(audio.resolve())]
    command += ["-af", ",".join(filters), "-f", "s16le", "-ac", "1", "-ar", str(RATE), "-"]
    done = subprocess.run(  # noqa: S603 - our own command, without a shell
        command, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
    )
    if done.returncode:
        reason = done.stderr.decode("utf-8", "replace").strip()[-300:]
        raise VoiceError(f"The sound of a line cannot be read: {reason}")
    samples = array("h", done.stdout)
    peaks = [
        max(max(piece), -min(piece))
        for start in range(0, len(samples), WINDOW)
        if (piece := samples[start : start + WINDOW])
    ]
    limit = max(peaks, default=0) * QUIET
    loud = [number for number, peak in enumerate(peaks) if peak > max(limit, 30)]
    if not loud:
        raise VoiceError("The voice gave a line without any sound. Run this step again")
    first = max(0, loud[0] * WINDOW - round(BEFORE * RATE))
    last = min(len(samples), (loud[-1] + 1) * WINDOW + round(AFTER * RATE))
    return Clip(samples[first:last], _spoken(loud, first), first / RATE)


def _spoken(loud: Sequence[int], first: int) -> tuple[tuple[float, float], ...]:
    spans = [[loud[0], loud[0] + 1]]
    for window in loud[1:]:
        if (window - spans[-1][1]) * WINDOW / RATE >= LONG_SILENCE:
            spans.append([window, window + 1])
        else:
            spans[-1][1] = window + 1
    return tuple(((a * WINDOW - first) / RATE, (b * WINDOW - first) / RATE) for a, b in spans)


def join(clips: Sequence[Clip], audio: Path) -> tuple[list[float], float]:
    """Writes one WAV file. Returns when each line starts, and the length of the whole."""
    whole, starts = array("h"), []
    for number, clip in enumerate(clips):
        if number:
            whole.frombytes(bytes(2 * round(PAUSE * RATE)))
        starts.append(len(whole) / RATE)
        whole.extend(clip.samples)
    with wave.open(str(audio), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(RATE)
        file.writeframes(whole.tobytes())
    return starts, round(len(whole) / RATE, 3)
