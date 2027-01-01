"""What the app expects from each outside tool.

Every tool has a real version and a fake one (see fakes.py). The rest of the app only knows
these descriptions, so a tool can be replaced without changing anything else.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

FRAMES_PER_SECOND = 24


class Claude(Protocol):
    def ask(self, prompt: str, schema: dict[str, Any], tools: Sequence[str] = ()) -> Any:
        """Answers in the format of the JSON schema, using only the tools listed.

        Raises PlanLimit if it must wait.
        """


class PlanLimit(Exception):
    """Claude's plan has no room left for now. The step waits instead of failing."""

    def __init__(self, reason: str, until: datetime | None = None):
        self.until = until or datetime.now(UTC) + timedelta(minutes=30)
        time = self.until.astimezone().strftime("%d %b, %H:%M")
        super().__init__(f"{reason}. The next try is on {time}")


@dataclass(frozen=True)
class Word:
    text: str
    start: float  # seconds from the beginning of the audio
    end: float


@dataclass(frozen=True)
class Speech:
    audio: Path
    words: tuple[Word, ...]
    seconds: float
    service: str
    voice: str
    is_draft: bool  # a draft voice may never be published


class VoiceError(Exception):
    """The voice could not speak. The message says why."""


class VoiceUnavailable(VoiceError):
    """This service cannot speak now, and nothing was paid, so another one may do it."""


class Voice(Protocol):
    service: str
    voice: str
    is_draft: bool
    monthly_limit: int | None  # characters

    def billed(self, text: str, speed: int = 0) -> int:
        """How many characters the service counts for this text."""

    def speak(self, text: str, audio: Path, speed: int = 0) -> Speech:
        """Reads the text aloud into the audio file and says when each word is spoken.

        `speed` is a percentage: 5 speaks 5% faster.
        """


@dataclass(frozen=True)
class Actor:
    """A voice that can play a person. The name is what the service calls it."""

    name: str
    gender: str
    about: str  # accent and personality
    key: str = ""  # the same for the same voice at another service, such as en-us-guy


@dataclass(frozen=True)
class Part:
    """A line, and the name of the voice that says it."""

    text: str
    actor: str


@dataclass(frozen=True)
class Take:
    """A line that was said. The times of its words are None if the service gives none."""

    audio: Path
    words: tuple[Word, ...] | None = None


class VoiceActors(Protocol):
    """A service with many voices, for a narrator and characters."""

    service: str
    is_draft: bool

    def actors(self, language: str) -> list[Actor]:
        """The voices that may be used. Raises VoiceUnavailable if another service may speak."""

    def speak_all(self, parts: Sequence[Part], language: str, folder: Path) -> list[Take]:
        """Says each line, and gives one take per line, in the same order.

        Raises VoiceUnavailable only if nothing was paid.
        """

    def credits(self) -> float | None:
        """What is left on the account, if the service says it. Never fails."""


@dataclass(frozen=True)
class Shot:
    name: str
    seconds: float
    scene: dict[str, Any]

    @property
    def frames(self) -> int:
        return max(1, round(self.seconds * FRAMES_PER_SECOND))


class Engine3D(Protocol):
    def render(self, shot: Shot, folder: Path, percent: int = 100) -> list[Path]:
        """Renders the frames missing from the folder, and returns all of them in order.

        `percent` makes smaller pictures for previews. Raises Paused if the app is closing.
        """


class Paused(Exception):
    """The app is closing. The step waits, and goes on at the next start."""


class TextsError(Exception):
    """The texts of a video could not be drawn. The message says why."""


class BadDesign(Exception):
    """This design may not run, or it stops. The message says what to repair."""


class TextEngine(Protocol):
    """Draws the animated texts over a video. A design is code; None is the app's own."""

    def check(self, design: Path | None, texts: Mapping[str, Any], folder: Path) -> list[str]:
        """Measures the design in every picture. Returns what a viewer could not read.

        Raises BadDesign if its code may not run or stops, as the other two do.
        """

    def stills(
        self,
        design: Path | None,
        texts: Mapping[str, Any],
        folder: Path,
        frames: Sequence[int],
        percent: int,
    ) -> list[Path]:
        """Makes some of the pictures, counted from 1. They are transparent."""

    def render(
        self, design: Path | None, texts: Mapping[str, Any], folder: Path, percent: int = 100
    ) -> Path:
        """Makes every picture. Returns the folder that has them: text_0001.png, and so on."""


class MusicError(Exception):
    """The music of a video could not be made. The message says why."""


class Musician(Protocol):
    """Makes one piece of original music, without a voice. The app tries them in order."""

    name: str
    takes_energies: bool  # whether the music itself follows the shots

    def missing(self) -> str | None:
        """Why it cannot work on this computer, in words for the owner. None if it can."""

    def make(
        self, order: Mapping[str, Any], spec: Mapping[str, Any], seed: int, folder: Path
    ) -> Path:
        """`order` says how it sounds, `spec` how long it is and where it grows.

        Another seed gives another piece. Raises MusicError if it fails.
        """

    def stop(self) -> None:
        """The app is closing."""


class YouTube(Protocol):
    def upload(self, video: Path, title: str, description: str) -> str:
        """Uploads a private video and returns its YouTube ID.

        Raises NothingUploaded only if it is certain that nothing reached YouTube.
        """

    def find(self, code: str) -> str | None:
        """Looks for a code in the descriptions of the channel's videos, private ones included."""

    def schedule(self, youtube_id: str, when: datetime) -> None:
        """Makes a private video public at the given time."""

    def results(self, youtube_id: str) -> dict[str, Any]:
        """Reads the video's views and other results."""


class Pages(Protocol):
    def read(self, url: str) -> str:
        """Gives the text of a public web page. Raises PageError if it cannot be read."""

    def picture(self, url: str) -> bytes:
        """Gives a public picture, or the main one of a page. Raises PageError if there is none."""


class NothingUploaded(Exception):
    """The upload failed before anything reached YouTube, so trying again is safe."""


@dataclass(frozen=True)
class Modules:
    claude: Claude
    voice: Voice
    engine: Engine3D
    youtube: YouTube
    pages: Pages
    texts: TextEngine
    music: Sequence[Musician] = ()  # the best one first
