"""The `shorts-studio music` commands: installing the AI model, and a short test of it."""

import time
from pathlib import Path

from shorts_studio import music_model
from shorts_studio.modules import MusicError
from shorts_studio.music_check import fit
from shorts_studio.worker import AlreadyRunning, only_worker

SECONDS = 10
ORDER = {
    "description": "light and curious film music, plucked strings, soft marimba, warm bass",
    "bpm": 100,
    "key": "G major",
    "beats": 4,
}


def use_music(action: str, data: Path) -> int:
    try:
        with only_worker(data):  # the app may be using the graphics card
            if action == "install":
                music_model.install(data)
                return 0
            return check(data)
    except AlreadyRunning:
        print("Close the app first: both need the graphics card")
    except (MusicError, OSError) as error:
        print(error)
    return 1


def check(data: Path) -> int:
    folder = data / "music" / "check"
    start = time.monotonic()
    piece = music_model.AceStep(data).make(ORDER, {"duration": SECONDS}, 1, folder)
    made = fit(piece, SECONDS, [], folder / "check.wav", trim=True)
    for note in made.notes:
        print(note)
    print(f"ACE-Step works: {SECONDS} seconds of music in {time.monotonic() - start:.0f} seconds")
    print(f"Listen to it: {made.audio}")
    return 0
