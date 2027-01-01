"""Joins the pictures, the voice and the texts into a video, with FFmpeg."""

import re
import subprocess
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import imageio_ffmpeg

from shorts_studio import dialogue
from shorts_studio.modules import FRAMES_PER_SECOND

WIDTH, HEIGHT = 1080, 1920  # the texts are placed for this size, then follow the video's
MOST_WORDS, MOST_LETTERS = 4, 20  # in one caption
SILENCE = -60  # LUFS
LOUDNESS = -14  # LUFS; about the level that YouTube plays videos at
NO_PEAKS = "alimiter=limit=0.84:level=disabled"  # at most -1.5 dB, so nothing crackles
TEXT_PICTURES = "text_%04d.png"  # as the text engine names them
STAYS = 0.35  # seconds that a caption stays after its last word

# Positions leave room for YouTube's own buttons, at the bottom and on the right.
STYLES = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {WIDTH}
PlayResY: {HEIGHT}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, \
Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, \
Alignment, MarginL, MarginR, MarginV, Encoding
Style: caption,Arial,86,&H00FFFFFF,&H00FFFFFF,&H00100C0A,&H80000000,-1,0,0,0,100,100,0,0,1,7,3,2,\
90,170,560,1
Style: countdown,Arial,112,&H00FFFFFF,&H00FFFFFF,&H00100C0A,&H80000000,-1,0,0,0,100,100,2,0,1,6,3,\
8,60,60,120,1
Style: note,Arial,34,&H00F0F0F0,&H00FFFFFF,&H00100C0A,&H80000000,0,0,0,0,100,100,0,0,1,3,1,8,\
140,140,250,1
Style: extra,Arial,54,&H00B4E6FF,&H00FFFFFF,&H00100C0A,&H80000000,-1,0,0,0,100,100,0,0,1,5,2,8,\
110,110,370,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
SPOKEN_NOW = r"{\c&H3CC8FF&}"  # warm yellow
NARRATOR = r"{\c&HFFFFFF&}"
CHARACTERS = (r"{\c&HFFD9A0&}", r"{\c&HD9B9FF&}")  # light blue, then pink


class VideoError(Exception):
    """The video could not be made. The message says why."""


def write_texts(
    path: Path,
    words: Sequence[Mapping[str, Any]],
    lines: Sequence[Mapping[str, Any]],
    seconds: float,
    note: str = "",
    extras: Mapping[str, str] | None = None,
    countdown: int | None = None,
) -> None:
    """Writes the captions, the countdown, the source note and the extra texts of the video."""
    events, colors = [], _colors(lines)
    for caption, last in _timed_captions(words, seconds):
        color = colors.get(caption[0]["line"], "")
        after_word = color or NARRATOR
        for place, word in enumerate(caption):
            start = word["start"]
            end = caption[place + 1]["start"] if place + 1 < len(caption) else last
            shown = [
                f"{SPOKEN_NOW}{_plain(w['text'])}{after_word}" if w is word else _plain(w["text"])
                for w in caption
            ]
            events.append((start, end, "caption", color + " ".join(shown)))
    for start, end, text in _timed_countdown(countdown, seconds):
        events.append((start, end, "countdown", text))
    if note:
        events.append((0, seconds, "note", _plain(note)))
    for line in lines:
        text = (extras or {}).get(line["id"], "")
        if text:
            events.append((line["start"], line["end"] + STAYS, "extra", _plain(text)))
    body = "".join(
        f"Dialogue: 0,{_clock(start)},{_clock(end)},{style},,0,0,0,,{text}\n"
        for start, end, style, text in events
        if end > start
    )
    path.write_text(STYLES + body, encoding="utf-8")


def text_data(
    words: Sequence[Mapping[str, Any]],
    lines: Sequence[Mapping[str, Any]],
    seconds: float,
    note: str = "",
    extras: Mapping[str, str] | None = None,
    countdown: int | None = None,
) -> dict[str, Any]:
    """The same texts for an animated design, with picture numbers in place of seconds.

    `remotion/src/kit/texts.ts` describes this format.
    """
    frames = round(seconds * FRAMES_PER_SECOND)

    def times(start: float, end: float) -> dict[str, int]:
        first = min(round(start * FRAMES_PER_SECOND), frames - 1)
        return {"from": first, "to": min(max(first + 1, round(end * FRAMES_PER_SECOND)), frames)}

    speakers = _speakers(lines)
    return {
        "width": WIDTH,
        "height": HEIGHT,
        "fps": FRAMES_PER_SECOND,
        "frames": frames,
        "captions": [
            times(caption[0]["start"], last)
            | {
                "speaker": speakers.get(caption[0]["line"], 0),
                "words": [{"text": w["text"]} | times(w["start"], w["end"]) for w in caption],
            }
            for caption, last in _timed_captions(words, seconds)
        ],
        "countdown": [
            times(start, end) | {"text": text}
            for start, end, text in _timed_countdown(countdown, seconds)
        ],
        "note": note,
        "extras": [
            times(line["start"], line["end"] + STAYS) | {"text": text}
            for line in lines
            if (text := (extras or {}).get(line["id"], ""))
        ],
        "graphics": [],
        "shots": [],
        "faces": [],
        "things": [],
    }


def _timed_captions(
    words: Sequence[Mapping[str, Any]], seconds: float
) -> Iterator[tuple[list[Mapping[str, Any]], float]]:
    """Each caption, and when it leaves."""
    captions = group_words(words)
    for number, caption in enumerate(captions):
        after = captions[number + 1][0]["start"] if number + 1 < len(captions) else seconds
        yield caption, min(after, caption[-1]["end"] + STAYS)


def _timed_countdown(countdown: int | None, seconds: float) -> Iterator[tuple[float, float, str]]:
    if not countdown:
        return
    # It reaches zero half a second before the end, so that the zero can be seen.
    each = max(0.1, seconds - 0.5) / countdown
    for left in range(countdown, -1, -1):
        start = (countdown - left) * each
        yield start, seconds if left == 0 else start + each, f"{left // 60}:{left % 60:02}"


def _colors(lines: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """The color of the lines that a character says. The narrator's captions stay white."""
    return {line: CHARACTERS[(n - 1) % len(CHARACTERS)] for line, n in _speakers(lines).items()}


def speaker_numbers(lines: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """The number of each character, from 1, as the captions use it."""
    numbers = _speakers(lines)
    return {line["speaker"]: numbers[line["id"]] for line in lines if line["id"] in numbers}


def _speakers(lines: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """The number of the character who says each line, from 1. The narrator's are left out."""
    said = {line["id"]: line["speaker"] for line in lines if line.get("speaker", "")}
    people = [who for who in dict.fromkeys(said.values()) if who != dialogue.NARRATOR]
    return {line: people.index(who) + 1 for line, who in said.items() if who in people}


def group_words(words: Sequence[Mapping[str, Any]]) -> list[list[Mapping[str, Any]]]:
    """Cuts the narration into short captions. A caption never mixes two lines or sentences."""
    captions: list[list[Mapping[str, Any]]] = []
    for word in words:
        now = captions[-1] if captions else []
        letters = sum(len(w["text"]) + 1 for w in now) + len(word["text"])
        full = len(now) >= MOST_WORDS or letters > MOST_LETTERS
        ended = now and (now[-1]["line"] != word["line"] or now[-1]["text"][-1:] in ".!?")
        if not now or full or ended:
            captions.append([word])
        else:
            now.append(word)
    return captions


def _plain(text: str) -> str:
    """Braces and backslashes would be read as orders."""
    return text.translate({ord("{"): "(", ord("}"): ")", ord("\\"): "/", ord("\n"): " "})


def _clock(seconds: float) -> str:
    hundredths = round(seconds * 100)
    minutes, rest = divmod(hundredths, 6000)
    return f"{minutes // 60}:{minutes % 60:02}:{rest // 100:02}.{rest % 100:02}"


def make_video(
    frames: Sequence[Path], audio: Path | None, texts: Path | None, video: Path, quality: int = 23
) -> None:
    """Sends the pictures to FFmpeg one after the other. A lower `quality` number is better.

    `texts` is a file of captions, or a folder of transparent pictures to lay over the video.
    """
    if not frames:
        raise VideoError("There are no pictures to join")
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error"]
    command += ["-f", "image2pipe", "-framerate", str(FRAMES_PER_SECOND), "-c:v", "png", "-i", "-"]
    if audio:
        command += ["-i", str(audio.resolve())]
    drawn = texts is not None and texts.is_dir()
    if drawn:
        command += ["-f", "image2", "-framerate", str(FRAMES_PER_SECOND), "-start_number", "1"]
        command += ["-i", str(texts.resolve() / TEXT_PICTURES)]
    # The name is relative, because a Windows path has characters that FFmpeg reads as orders.
    filters = [f"subtitles={texts.name}"] if texts and not drawn else []
    filters.append("scale=out_color_matrix=bt709:out_range=tv,format=yuv420p")
    if drawn:
        # Mixed as red, green and blue, so that the colors stay exact.
        number = 2 if audio else 1
        layers = f"[0:v]format=gbrp[a];[{number}:v]format=gbrap[b];[a][b]overlay=format=gbrp,"
        command += ["-filter_complex", f"{layers}{','.join(filters)}[v]", "-map", "[v]"]
        command += ["-map", "1:a"] if audio else []
    else:
        command += ["-vf", ",".join(filters)]
    command += ["-c:v", "libx264", "-crf", str(quality), "-preset", "medium"]
    # Without these marks, some players would show slightly different colors.
    command += ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
    command += ["-color_range", "tv", "-r", str(FRAMES_PER_SECOND)]
    if audio:
        command += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
        command += ["-af", f"volume={gain(audio):.2f}dB,{NO_PEAKS},apad"]
    command += ["-t", f"{len(frames) / FRAMES_PER_SECOND:.3f}", "-movflags", "+faststart"]
    command += ["-f", "mp4", str(video.resolve())]
    problems = video.with_suffix(".ffmpeg.txt")
    with problems.open("wb") as output:
        process = subprocess.Popen(  # noqa: S603 - our own command, without a shell
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=output,
            cwd=texts.parent if texts and not drawn else None,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            for frame in frames:
                process.stdin.write(frame.read_bytes())
            process.stdin.close()
        except OSError:
            pass  # FFmpeg stopped; its message below says why
        code = process.wait()
    if code or not video.is_file():
        reason = problems.read_text(encoding="utf-8", errors="replace").strip()[-400:]
        raise VideoError(f"The video could not be made: {reason or 'FFmpeg stopped'}")
    problems.unlink()


def lay_over(background: Path | None, texts: Path, made: Path) -> Path:
    """One picture of the video with its texts. Without a background, on plain grey."""
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(texts)]
    grey = ["-f", "lavfi", "-i", "color=0x5a5a5a:size=432x768"]
    command += ["-i", str(background)] if background else grey
    layers = "[1:v][0:v]scale=rw:rh[a];[a]format=gbrp[b];[0:v]format=gbrap[c]"
    command += ["-filter_complex", f"{layers};[b][c]overlay=format=gbrp", "-frames:v", "1"]
    done = subprocess.run(  # noqa: S603 - our own command, without a shell
        [*command, "-update", "1", str(made)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if done.returncode or not made.is_file():
        said = done.stderr.decode("utf-8", "replace").strip()[-300:]
        raise VideoError(f"The texts could not be laid over a picture: {said}")
    return made


def make_jpeg(picture: bytes, file: Path, longest: int = 1280) -> None:
    """A smaller JPEG of a picture from outside. Only these three kinds are ever read."""
    kinds = {b"\xff\xd8\xff": "mjpeg", b"\x89PNG": "png", b"RIFF": "webp"}
    kind = next((name for start, name in kinds.items() if picture.startswith(start)), None)
    if kind is None:
        raise VideoError("this picture has a kind that the app does not read")
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error"]
    command += ["-f", "image2pipe", "-c:v", kind, "-i", "-"]
    fit = f"scale='min({longest},iw)':'min({longest},ih)':force_original_aspect_ratio=decrease"
    command += ["-vf", fit, "-frames:v", "1", "-update", "1", "-q:v", "3", str(file.resolve())]
    try:
        done = subprocess.run(  # noqa: S603 - our own command, without a shell
            command,
            input=picture,
            capture_output=True,
            timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as error:
        raise VideoError("this picture could not be read") from error
    if done.returncode or not file.is_file():
        raise VideoError("this picture could not be read")


def make_strip(pictures: Sequence[Path], strip: Path, width: int = 216, across: int = 5) -> None:
    """Puts small copies of the pictures side by side, in reading order."""
    across = min(across, len(pictures))
    down = -(-len(pictures) // across)
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error"]
    command += ["-f", "image2pipe", "-c:v", "png", "-i", "-"]
    command += ["-vf", f"scale={width}:-2,tile={across}x{down}:padding=6:color=white"]
    command += ["-frames:v", "1", "-update", "1", str(strip.resolve())]
    done = subprocess.run(  # noqa: S603 - our own command, without a shell
        command,
        input=b"".join(picture.read_bytes() for picture in pictures),
        capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if done.returncode or not strip.is_file():
        said = done.stderr.decode("utf-8", "replace").strip()[-300:]
        raise VideoError(f"The pictures could not be put side by side: {said}")


@dataclass(frozen=True)
class Measured:
    """What a finished video really contains."""

    size: tuple[int, int]
    seconds: float
    loudness: float | None  # LUFS; None without sound
    black: list[tuple[float, float]]  # moments without a picture, from and to


def measure(video: Path) -> Measured:
    """Plays a whole video, without showing it, and measures it."""
    said = _play(video, "-vf", "blackdetect=d=0.15:pix_th=0.06", "-af", "ebur128")
    size = re.search(r"Stream #.*Video:.*?, (\d+)x(\d+)", said)
    length = re.search(r"Duration: (\d+):(\d+):([\d.]+)", said)
    if not size or not length:
        raise VideoError(f"The finished video cannot be read: {said.strip()[-300:]}")
    hours, minutes, seconds = length.groups()
    black = re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", said)
    return Measured(
        size=(int(size[1]), int(size[2])),
        seconds=int(hours) * 3600 + int(minutes) * 60 + float(seconds),
        loudness=_loudness(said),
        black=[(float(start), float(end)) for start, end in black],
    )


def gain(audio: Path) -> float:
    """How many decibels to add to a sound, the same from start to end."""
    now = _loudness(_play(audio, "-af", "ebur128"))
    return 0.0 if now is None or now < SILENCE else LOUDNESS - now


def _loudness(said: str) -> float | None:
    levels = re.findall(r"^\s+I:\s+(-?[\d.]+) LUFS", said, re.MULTILINE)
    return float(levels[-1]) if levels else None


def _play(file: Path, *measures: str) -> str:
    """What FFmpeg says about a file when it plays it without showing it."""
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-nostats", "-i", str(file)]
    done = subprocess.run(  # noqa: S603 - our own command, without a shell
        [*command, *measures, "-f", "null", "-"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if done.returncode:
        raise VideoError(f"{file.name} cannot be read: {done.stderr.strip()[-300:]}")
    return done.stderr


def find_problems(found: Measured, has_voice: bool) -> list[str]:
    """What the owner should know before approving, in plain words."""
    problems = [f"The picture is black from {a:.1f} to {b:.1f} seconds" for a, b in found.black]
    if has_voice and (found.loudness is None or found.loudness < SILENCE):
        problems.append("The voice cannot be heard")
    elif has_voice and abs(found.loudness - LOUDNESS) > 4:
        problems.append(f"The sound is too {'loud' if found.loudness > LOUDNESS else 'quiet'}")
    return problems
