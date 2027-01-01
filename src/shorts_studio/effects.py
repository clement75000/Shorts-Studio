"""Small sound effects made from numbers, and the mix of the voice, the music and the effects.

Nothing is recorded or downloaded, so no effect needs a licence, and none belongs to one time or
country. The voice always wins: everything else goes down while someone speaks.
"""

import subprocess
import wave
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import imageio_ffmpeg
import numpy as np

from shorts_studio.modules import MusicError
from shorts_studio.video import NO_PEAKS, gain

RATE = 48_000
MUSIC_ALONE, MUSIC_UNDER = -9.0, -17.0  # dB from the voice, without and with someone who speaks
EFFECT_UNDER = -5.0  # dB more, while someone speaks
RAMP = 0.25  # seconds to go down before a word, and up after it
GAP = 0.6  # seconds; a shorter silence between two words belongs to the speech
LOUDNESS = {"quiet": -20.0, "normal": -14.0, "strong": -9.0}  # dB of the loudest moment
FADE = 0.02
LOUDEST = 0.84
VOICE_ABOVE = 10.0  # dB: the voice is at least this much above the music, or the music goes down
STEP = 0.8  # seconds in which the music gets louder or softer, when its energy changes
MOMENT = 0.2  # seconds: how long an effect is measured, at its loudest

type Sound = np.ndarray


def _time(seconds: float) -> Sound:
    return np.arange(round(seconds * RATE)) / RATE


def _noise(count: int, seed: int) -> Sound:
    return np.random.default_rng(seed).normal(0, 1, count)


def band(sound: Sound, low: float, high: float) -> Sound:
    """Keeps the frequencies between two limits, with soft edges."""
    pitch = np.fft.rfftfreq(len(sound), 1 / RATE)
    keep = 1 / (1 + (low / np.maximum(pitch, 1)) ** 4) / (1 + (pitch / high) ** 4)
    return np.fft.irfft(np.fft.rfft(sound) * keep, len(sound))


def _whoosh() -> Sound:
    t = _time(0.55)
    part = t / t[-1]
    low, high = band(_noise(len(t), 1), 200, 900), band(_noise(len(t), 2), 900, 4500)
    return (low * (1 - part) + high * part * 1.3) * np.sin(np.pi * part**1.6) ** 2


def _thud() -> Sound:
    t = _time(0.9)
    fall = 46 + 70 * np.exp(-t * 28)
    body = np.sin(2 * np.pi * np.cumsum(fall) / RATE) * np.exp(-t * 6.5)
    return body + band(_noise(len(t), 3), 60, 700) * np.exp(-t * 45) * 0.8


def _tick() -> Sound:
    t = _time(0.09)
    return (np.sin(2 * np.pi * 2350 * t) + 0.5 * np.sin(2 * np.pi * 3720 * t)) * np.exp(-t * 90)


def _rise() -> Sound:
    t = _time(1.6)
    part = t / t[-1]
    tone = np.sin(2 * np.pi * np.cumsum(140 * 2 ** (part * 1.6)) / RATE)
    return (tone * 0.5 + band(_noise(len(t), 4), 500, 5000) * 0.5) * part**2.4


def _pop() -> Sound:
    t = _time(0.13)
    return np.sin(2 * np.pi * np.cumsum(380 + 520 * np.exp(-t * 60)) / RATE) * np.exp(-t * 38)


def _shimmer() -> Sound:
    t = _time(1.5)
    made = np.zeros(len(t))
    for number, tone in enumerate((1318.5, 1760.0, 2217.5, 2637.0, 3520.0)):
        start = round(number * 0.055 * RATE)
        own = t[: len(t) - start]
        made[start:] += np.sin(2 * np.pi * tone * own) * np.exp(-own * 4.2) / (1 + number * 0.4)
    return made


def _heartbeat() -> Sound:
    t = _time(0.85)
    made = np.zeros(len(t))
    for start, loud in ((0.0, 1.0), (0.27, 0.7)):
        own = t[: len(t) - round(start * RATE)]
        beat = np.sin(2 * np.pi * np.cumsum(42 + 28 * np.exp(-own * 30)) / RATE)
        made[len(t) - len(own) :] += beat * np.exp(-own * 15) * loud
    return made


def _waves(count: int, seed: int, slow: float) -> Sound:
    """A slow, uneven change between 0 and 1."""
    points = np.random.default_rng(seed).uniform(0.35, 1, max(2, int(count / RATE / slow) + 2))
    return np.interp(np.arange(count) / RATE / slow, np.arange(len(points)), points)


def _rumble(seconds: float) -> Sound:
    count = round(seconds * RATE)
    return band(_noise(count, 5), 24, 95) * _waves(count, 6, 0.4)


def _wind(seconds: float) -> Sound:
    count = round(seconds * RATE)
    return band(_noise(count, 7), 180, 900) * _waves(count, 8, 0.9) ** 2


def _crackle(seconds: float) -> Sound:
    count = round(seconds * RATE)
    random = np.random.default_rng(9)
    sparks = np.zeros(count)
    for spot in random.integers(0, count, int(seconds * 22)):
        length = min(count - spot, round(random.uniform(0.002, 0.012) * RATE))
        fall = np.exp(-np.arange(length) / max(1, length) * 5)
        sparks[spot : spot + length] += random.normal(0, 1, length) * fall * random.uniform(0.2, 1)
    return band(sparks, 700, 7000) * 2 + band(_noise(count, 10), 60, 400) * 0.10


def _murmur(seconds: float) -> Sound:
    """Water that runs."""
    count = round(seconds * RATE)
    high = band(_noise(count, 11), 600, 3200) * _waves(count, 12, 0.13)
    return high + band(_noise(count, 13), 150, 600) * _waves(count, 14, 0.3)


# What Claude may use. Each has one clear meaning, whatever the story.
SHORT: dict[str, tuple[str, Callable[[], Sound]]] = {
    "whoosh": ("air, for something fast that passes. Its peak is on the moment", _whoosh),
    "thud": ("a deep, soft blow, for something heavy that lands or closes", _thud),
    "tick": ("one tick of a clock", _tick),
    "rise": ("tension that grows for 1.6 seconds and ends on the moment", _rise),
    "pop": ("a small, funny pop, for something that appears", _pop),
    "shimmer": ("small bells, for something precious or a good surprise", _shimmer),
    "heartbeat": ("one double beat of a heart", _heartbeat),
}
LONG: dict[str, tuple[str, Callable[[float], Sound]]] = {
    "rumble": ("a deep rumble of earth or big machines", _rumble),
    "wind": ("wind outside", _wind),
    "crackle": ("a small fire", _crackle),
    "water": ("water that runs", _murmur),
}
PEAKS = {"whoosh": 0.36, "rise": 1.6}  # seconds before the moment at which the sound starts


def make(name: str, seconds: float = 0.0) -> Sound:
    """An effect whose loudest moment is 1."""
    made = SHORT[name][1]() if name in SHORT else LONG[name][1](max(0.3, seconds))
    edge = min(round((FADE if name in SHORT else 0.4) * RATE), len(made) // 3)
    made[-edge:] *= np.linspace(1, 0, edge)
    if name in LONG:
        made[:edge] *= np.linspace(0, 1, edge)
    return made / max(np.max(np.abs(made)), 1e-9)


def length(name: str) -> float:
    """How long a short effect is heard, in seconds."""
    sound = np.abs(make(name))
    return float(np.flatnonzero(sound > 0.1)[-1] + 1) / RATE


def speech(words: Iterable[Mapping[str, Any]]) -> list[tuple[float, float]]:
    """The moments when someone speaks. Short silences belong to them."""
    spans: list[list[float]] = []
    for word in words:
        if spans and word["start"] - spans[-1][1] < GAP:
            spans[-1][1] = max(spans[-1][1], word["end"])
        else:
            spans.append([word["start"], word["end"]])
    return [(start, end) for start, end in spans]


@dataclass(frozen=True)
class Heard:
    """What was measured in the finished mix, in decibels."""

    voice_over_music: float | None  # None without music or without a voice
    # For each effect, how loud it is against everything else, then against the voice alone.
    effects: list[tuple[float, float]]


def mix(
    voice: Path,
    words: Sequence[Mapping[str, Any]],
    music: Path | None,
    cues: Sequence[Mapping[str, Any]],
    seconds: float,
    made: Path,
    levels: Sequence[tuple[float, float]] = (),
) -> Heard:
    """Writes the whole sound of a video, exactly as long as its pictures, and measures it.

    A cue has an `effect`, the second `at` which it happens, `to` for a long one, and a `loudness`.
    `levels` makes the music louder or softer: from which second, and by how many decibels.
    """
    count = round(seconds * RATE)
    spoken = _read(voice, count, gain(voice))
    level = np.sqrt(np.mean(spoken[np.abs(spoken).max(axis=1) > 0.01] ** 2) or 1e-9)
    talks = speech(words)
    behind, above = np.zeros_like(spoken), None
    if music:
        behind = _read(music, count, gain(music))
        behind *= (_curve(talks, count, MUSIC_ALONE, MUSIC_UNDER) * _steps(levels, count))[:, None]
        above = _least(spoken, behind, talks)
        if above is not None and above < VOICE_ABOVE:
            behind *= 10 ** ((above - VOICE_ABOVE) / 20)
            above = VOICE_ABOVE
    under = _curve(talks, count, 0, EFFECT_UNDER)
    added, alone = np.zeros(count), []
    for cue in cues:
        sound = make(cue["effect"], cue.get("to", 0) - cue["at"])
        start = round((cue["at"] - PEAKS.get(cue["effect"], 0)) * RATE)
        sound = sound[max(0, -start) :]
        start = max(0, start)
        sound = sound[: max(0, count - start)]
        sound = sound * under[start : start + len(sound)] * 10 ** (LOUDNESS[cue["loudness"]] / 20)
        # The effects follow the voice, whatever loudness its file has.
        sound *= min(1.0, level / 0.12)
        added[start : start + len(sound)] += sound
        alone.append((start, sound))
    effects = [_against(start, sound, spoken, behind) for start, sound in alone]
    whole = spoken + behind + added[:, None]
    if (peak := np.max(np.abs(whole))) > LOUDEST:
        whole *= LOUDEST / peak
    write(made, whole)
    return Heard(above, effects)


def _power(sound: Sound) -> float:
    return 10 * float(np.log10(np.mean(sound**2) + 1e-12)) if len(sound) else -120.0


def _least(spoken: Sound, behind: Sound, talks: Sequence[tuple[float, float]]) -> float | None:
    """How far the voice is above the music, where this is the least."""
    spans = [slice(round(a * RATE), round(b * RATE)) for a, b in talks]
    found = [
        _power(spoken[span]) - _power(behind[span]) for span in spans if _power(spoken[span]) > -60
    ]
    return round(min(found), 1) if found else None


def _against(start: int, sound: Sound, spoken: Sound, behind: Sound) -> tuple[float, float]:
    """An effect at its loudest moment, against all the rest and against the voice."""
    size = round(MOMENT * RATE)
    parts = [_power(sound[at : at + size]) for at in range(0, max(1, len(sound) - size), size // 4)]
    at = int(np.argmax(parts)) * (size // 4)
    there = slice(start + at, start + at + size)
    rest = spoken[there] + behind[there]
    return round(max(parts) - _power(rest), 1), round(max(parts) - _power(spoken[there]), 1)


def _steps(levels: Sequence[tuple[float, float]], count: int) -> Sound:
    """The loudness that `levels` asks for at each moment, with soft changes."""
    if not levels:
        return np.ones(count)
    times, wanted = [0.0], [levels[0][1]]
    for at, decibels in levels[1:]:
        times += [max(times[-1], at - STEP / 2), at + STEP / 2]
        wanted += [wanted[-1], decibels]
    return 10 ** (np.interp(np.arange(count) / RATE, times, wanted) / 20)


def write(made: Path, sound: Sound) -> None:
    """Saves two channels, each from -1 to 1."""
    with wave.open(str(made), "wb") as file:
        file.setnchannels(2)
        file.setsampwidth(2)
        file.setframerate(RATE)
        file.writeframes((np.clip(sound, -1, 1) * 32767).astype("<i2").tobytes())


def _curve(talks: Sequence[tuple[float, float]], count: int, alone: float, under: float) -> Sound:
    """How loud something is at each moment: it goes down before someone speaks."""
    t = np.arange(count) / RATE
    talking = np.zeros(count)
    for start, end in talks:
        up = np.clip((t - start + RAMP) / RAMP, 0, 1)
        down = np.clip((end + RAMP - t) / RAMP, 0, 1)
        talking = np.maximum(talking, np.minimum(up, down))
    return 10 ** ((alone + (under - alone) * talking) / 20)


def _read(audio: Path, count: int, decibels: float) -> Sound:
    """A file as two channels, with the length of the video."""
    found = read(audio, f"volume={decibels:.2f}dB,{NO_PEAKS}")[:count]
    return np.pad(found, ((0, count - len(found)), (0, 0)))


def read(audio: Path, change: str = "anull") -> Sound:
    """A file as two channels. `change` is a filter of FFmpeg."""
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-i", str(audio.resolve())]
    command += ["-af", change, "-f", "f32le", "-ac", "2"]
    done = subprocess.run(  # noqa: S603 - our own command, without a shell
        [*command, "-ar", str(RATE), "-"],
        capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if done.returncode:
        reason = done.stderr.decode("utf-8", "replace").strip()[-300:]
        raise MusicError(f"{audio.name} cannot be read: {reason}")
    return np.frombuffer(done.stdout, "<f4").reshape(-1, 2).astype(float)
