"""The edit: the finished video, from the full-size pictures, the voice and the texts."""

from pathlib import Path
from typing import Any

from shorts_studio.concepts import Concept
from shorts_studio.soundtrack import audio_of
from shorts_studio.texts import over_video
from shorts_studio.video import (
    HEIGHT,
    WIDTH,
    VideoError,
    find_problems,
    make_video,
    measure,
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
    video = job.folder / "video.mp4"
    fitted = (job.results.get("preview") or {}).get("texts")
    make_video(frames, audio_of(job), over_video(job, concept, 100, fitted), video, QUALITY)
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
