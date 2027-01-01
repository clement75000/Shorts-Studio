"""Turns the approved script into speech, and finds when each line and each word is spoken.

Those times set the length of the shots and the captions.
"""

import logging
import re
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from shorts_studio import casting, sound
from shorts_studio.concepts import Concept
from shorts_studio.dialogue import speaker, speakers
from shorts_studio.modules import Part, Take, VoiceActors, VoiceUnavailable, Word
from shorts_studio.worker import Job

log = logging.getLogger(__name__)

FASTEST = 12  # percent; faster than this sounds rushed
FARTHEST = 40  # characters; a piece found farther ahead is another word that looks the same


class NarrationError(Exception):
    """The voice does not fit the video. The message says what to do."""


@dataclass(frozen=True)
class Place:
    """A word of the script, and where it stands in the text sent to the voice."""

    line: str
    text: str  # as shown in the captions
    start: int
    end: int


def narrate(job: Job, concept: Concept, pronunciations: Path) -> Any:
    lines = [line for line in job.results["script"]["lines"] if line["spoken"]]
    if not lines:
        raise NarrationError("The script has nothing to say. Run the script step again")
    names = load_names(pronunciations / f"{job.project.language}.toml")
    # The services with many voices. The draft voice only has a narrator.
    refusals = []
    for company in getattr(job.modules.voice, "companies", list)():
        try:
            result = perform(job, concept, company, lines, names)
        except VoiceUnavailable as error:
            log.warning("%s cannot speak: %s", company.service, error)
            refusals.append(f"{company.service}: {error}")
            continue
        return result | {"instead_of": " ".join(refusals)}
    if refusals:
        raise NarrationError(f"No voice can speak now. {' '.join(refusals)}")
    if speakers(job.results["script"]):
        raise NarrationError(
            "Characters speak in this script, and the voice in use only has a narrator. Let"
            " Claude choose the voices: shorts-studio voice use auto. Then run this step again"
        )
    text, places = prepare(lines, names)

    audio, speed = job.folder / "voice.audio", 0
    speech = job.modules.voice.speak(text, audio)
    if speech.seconds > concept.longest:
        # A little too long: speak slightly faster rather than write everything again.
        speed = _faster(speech.seconds, concept)
        speech = job.modules.voice.speak(text, audio, speed)
        if speech.seconds > concept.longest:
            raise _too_long(speech.seconds, concept)
    words = time_words(text, places, speech.words)
    return {
        "audio": str(audio),
        "service": speech.service,
        "voice": speech.voice,
        "is_draft": speech.is_draft,
        "speed": speed,
        "seconds": speech.seconds,
        "lines": time_lines(words),
        "words": words,
        "said": {name: said for name, said in names.items() if said in text},
    }


def _faster(seconds: float, concept: Concept) -> int:
    speed = round((seconds / concept.longest - 1) * 100) + 2
    if speed > FASTEST:
        raise _too_long(seconds, concept)
    return speed


def _too_long(seconds: float, concept: Concept) -> NarrationError:
    return NarrationError(
        f"The narration lasts {seconds:.0f} seconds, and the longest video is"
        f" {concept.longest}. Refuse the script or run it again, and ask for fewer words"
    )


# --- With one voice per speaker ---------------------------------------------------------------


def perform(
    job: Job,
    concept: Concept,
    company: VoiceActors,
    lines: Sequence[Mapping[str, Any]],
    names: Mapping[str, str],
) -> dict[str, Any]:
    """Each speaker has their own voice. The app joins the lines, so it knows when each starts."""
    language = job.project.language
    cast = casting.choose_voices(job, concept, lines, company.actors(language))
    voices = {person["id"]: person["voice"] for person in cast}
    said_by = {line["id"]: speaker(line) for line in lines}
    texts = [prepare([line], names) for line in lines]
    parts = [
        Part(text, voices[said_by[line["id"]]])
        for (text, _), line in zip(texts, lines, strict=True)
    ]
    takes = company.speak_all(parts, language, job.folder)

    audio, speed = job.folder / "voice.audio", 0
    clips = [sound.read_line(take.audio) for take in takes]
    starts, seconds = sound.join(clips, audio)
    if seconds > concept.longest:
        speed = _faster(seconds, concept)
        clips = [sound.read_line(take.audio, speed) for take in takes]
        starts, seconds = sound.join(clips, audio)
        if seconds > concept.longest:
            raise _too_long(seconds, concept)
    words, exact = [], True
    for (text, places), take, clip, start in zip(texts, takes, clips, starts, strict=True):
        heard = heard_words(text, places, take, clip, start, speed)
        exact = exact and heard is not None
        words += heard or share_words(places, clip, start)
    casting.remember(job, concept, cast)
    said = " ".join(text for text, _ in texts)
    return {
        "audio": str(audio),
        "service": company.service,
        "voice": ", ".join(casting.short(voice) for voice in voices.values()),
        "is_draft": company.is_draft,
        "speed": speed,
        "seconds": seconds,
        "lines": [line | {"speaker": said_by[line["id"]]} for line in time_lines(words)],
        "words": words,
        "said": {name: heard for name, heard in names.items() if heard in said},
        "cast": cast,
        "credits_left": company.credits(),
        "exact_words": exact,
    }


def heard_words(
    text: str, places: Sequence[Place], take: Take, clip: sound.Clip, start: float, speed: int
) -> list[dict[str, Any]] | None:
    """When each word of a line is said, if the service told it. The silence before it was cut."""
    if not take.words:
        return None
    try:
        words = time_words(text, places, take.words)
    except NarrationError:
        return None  # the times are of no use, and the sound is good

    def moment(time: float) -> float:
        return round(start + min(max(time / (1 + speed / 100) - clip.cut, 0), clip.seconds), 3)

    return [word | {name: moment(word[name]) for name in ("start", "end")} for word in words]


def share_words(places: Sequence[Place], clip: sound.Clip, start: float) -> list[dict[str, Any]]:
    """About when each word of a line is said: a long word takes more of the line's time."""
    sizes = [sum(letter.isalnum() for letter in place.text) for place in places]
    sizes = [size + 1 if size else 0 for size in sizes]  # a dash is not spoken
    total, done, words = sum(sizes) or 1, 0, []
    for place, size in zip(places, sizes, strict=True):
        begin, done = clip.moment(done / total), done + size
        end = clip.moment(done / total)
        words.append(
            {
                "line": place.line,
                "text": place.text,
                "start": round(start + begin, 3),
                "end": round(start + end, 3),
            }
        )
    return words


# --- What the voice reads ---------------------------------------------------------------------


def load_names(path: Path) -> dict[str, str]:
    try:
        names = tomllib.loads(path.read_text(encoding="utf-8"))["names"]
    except FileNotFoundError:
        return {}
    except (tomllib.TOMLDecodeError, UnicodeDecodeError, KeyError) as error:
        raise NarrationError(f"pronunciations/{path.name} cannot be read: {error}") from error
    for name, said in names.items():
        if not isinstance(said, str) or not said.strip() or len(name.split()) != 1:
            raise NarrationError(
                f'pronunciations/{path.name}: write {name} as one word = "how it sounds"'
            )
    return names


def prepare(
    lines: Sequence[Mapping[str, Any]], names: Mapping[str, str]
) -> tuple[str, list[Place]]:
    """The text for the voice, with respelled names, and the place of each caption word in it."""
    text, places = "", []
    for line in lines:
        for word in line["spoken"].split():
            said = respell(word, names)
            text += " " if text else ""
            places.append(Place(line["id"], word, len(text), len(text) + len(said)))
            text += said
    return text, places


def respell(word: str, names: Mapping[str, str]) -> str:
    """Changes a name inside a word, and keeps what is around it, such as 's or a comma."""
    for name, said in names.items():
        word, changed = re.subn(rf"(?<!\w){re.escape(name)}(?!\w)", lambda _, s=said: s, word)
        if changed:
            break
    return word


# --- When it is said --------------------------------------------------------------------------


def time_words(text: str, places: Sequence[Place], spoken: Sequence[Word]) -> list[dict[str, Any]]:
    """Gives each caption word its time.

    The voice reports its own words, cut in its own way: "well-known," may come back as "well" and
    "known", and a respelled name as several pieces. So each piece is looked for in the text, in
    order.
    """
    times: list[list[Word]] = [[] for _ in places]
    lower, cursor = text.casefold(), 0
    if len(lower) != len(text):
        lower = text  # a few rare letters change length; then capitals must match
    for piece in spoken:
        wanted = piece.text.casefold() if lower is not text else piece.text
        at = lower.find(wanted, cursor, cursor + FARTHEST + len(wanted))
        if at < 0 or not wanted:
            continue
        cursor = at + len(wanted)
        for place, found in zip(places, times, strict=True):
            if place.start < cursor and at < place.end:
                found.append(piece)
    if sum(not found for found in times) > len(places) / 4:
        raise NarrationError("The voice's word timings do not match the script. Run it again")

    timed, last = [], 0.0
    for number, (place, found) in enumerate(zip(places, times, strict=True)):
        if found:
            start, end = found[0].start, found[-1].end
        else:  # nothing to say, such as a dash: it shows between its neighbors
            following = next((later[0].start for later in times[number:] if later), last)
            start, end = last, max(last, following)
        last = end
        timed.append({"line": place.line, "text": place.text, "start": start, "end": end})
    return timed


def time_lines(words: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    lines: dict[str, dict[str, Any]] = {}
    for word in words:
        line = lines.setdefault(word["line"], {"id": word["line"], "start": word["start"]})
        line["end"] = word["end"]
    return list(lines.values())
