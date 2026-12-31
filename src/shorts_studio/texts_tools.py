"""The `shorts-studio texts` commands: installing Remotion, and a short test of it."""

from pathlib import Path

from shorts_studio import remotion_engine
from shorts_studio.fakes import _plain_png
from shorts_studio.modules import FRAMES_PER_SECOND, BadDesign, TextsError
from shorts_studio.paths import DATA
from shorts_studio.video import VideoError, make_video, text_data

SECONDS = 3
CHECK = "The app draws these words"


def use_texts(action: str, data: Path = DATA) -> int:
    try:
        if action == "install":
            if remotion_engine.is_installed():
                print("Remotion: ready")
                return 0
            return 0 if remotion_engine.prepare() else 1
        return check(data)
    except (TextsError, BadDesign, VideoError) as error:
        print(error)
        return 1


def check(data: Path) -> int:
    """Draws the app's own design on a plain picture, and measures it."""
    folder = data / "texts-check"
    each = SECONDS / (len(CHECK.split()) + 1)
    words = [
        {"text": word, "start": n * each, "end": (n + 1) * each, "line": "line-1"}
        for n, word in enumerate(CHECK.split())
    ]
    lines = [{"id": "line-1", "start": 0, "end": SECONDS - each}]
    texts = text_data(words, lines, SECONDS, "A small note", {"line-1": "Test"}, countdown=60)
    engine = remotion_engine.Remotion(data)
    mistakes = engine.check(None, texts, folder)
    for mistake in mistakes:
        print(f"Problem: {mistake}")
    drawn = engine.render(None, texts, folder, 40)
    video = folder / "check.mp4"
    plain = folder / "plain.png"
    plain.write_bytes(_plain_png(432, 768, b"\x46\x5a\x6e"))
    make_video([plain] * (SECONDS * FRAMES_PER_SECOND), None, drawn, video)
    print(f"Remotion works. Look at the video: {video}")
    return 1 if mistakes else 0
