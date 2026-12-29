"""The edit: the finished video, from the full-size pictures, the voice and the texts."""

from pathlib import Path
from typing import Any

from shorts_studio.concepts import Concept
from shorts_studio.video import (
    HEIGHT,
    WIDTH,
    VideoError,
    find_problems,
    make_video,
    measure,
    write_texts,
)
from shorts_studio.worker import Job

QUALITY = 17  # nearly without loss, because YouTube compresses the video again
LONGEST_GAP = 0.1  # seconds between the planned length and the real one


def edit_video(job: Job, concept: Concept) -> Any:
    plan, voice = job.results["shot_list"], job.results.get("voice")
    frames = [
        Path(shot["folder"]) / f"frame_{number:04}.png"
        for shot in job.results["render"]["shots"]
        for number in range(1, shot["frames"] + 1)
    ]
    missing = sum(not frame.is_file() for frame in frames)
    if missing or len(frames) != plan["frames"]:
        raise VideoError(
            f"{missing or 'Some'} of the full-size pictures are missing. Run the Full render step"
            " again: it only makes the missing ones"
        )
    audio = Path(voice["audio"]) if voice else None
    video = job.folder / "video.mp4"
    make_video(frames, audio, write_video_texts(job, concept), video, QUALITY)
    # The file itself is checked, not only the order that made it.
    found = measure(video)
    if found.size != (WIDTH, HEIGHT) or abs(found.seconds - plan["seconds"]) > LONGEST_GAP:
        raise VideoError(
            f"The video is {found.size[0]} x {found.size[1]} and {found.seconds:.1f} seconds long,"
            f" instead of {WIDTH} x {HEIGHT} and {plan['seconds']:.1f} seconds"
        )
    return {
        "video": str(video),
        "seconds": plan["seconds"],
        "megabytes": round(video.stat().st_size / 1e6, 1),
        "problems": find_problems(found, has_voice=voice is not None),
    }


def write_video_texts(job: Job, concept: Concept) -> Path | None:
    """The captions, countdown, source note and extra texts, for the preview and the edit."""
    voice = job.results.get("voice")
    if not voice:
        return None
    script = job.results["script"]
    texts = job.folder / "texts.ass"
    write_texts(
        texts,
        voice["words"],
        voice["lines"],
        job.results["shot_list"]["seconds"],
        note=script.get("source_note", ""),
        extras={line["id"]: line["on_screen"] for line in script["lines"]},
        countdown=concept.countdown,
    )
    return texts
