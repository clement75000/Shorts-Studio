"""Claude chooses a voice for the narrator and for each character.

The ttsforfree skill says how to choose. The code checks every name, and speaks. A narrator keeps
the same voice in every video of a concept, and so does a character of its universe. No voice is a
default: each new series gets its own narrator.
"""

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from shorts_studio import paths, universe
from shorts_studio.concepts import Concept
from shorts_studio.dialogue import NARRATOR, speaker
from shorts_studio.lessons import for_prompt
from shorts_studio.modules import Actor
from shorts_studio.schemas import TEXT, fields, list_of, one_of
from shorts_studio.skill_log import at_work
from shorts_studio.skills import SkillError
from shorts_studio.worker import Job

NARRATOR_IS = {"id": NARRATOR, "name": "Narrator", "who": "Tells the story"}
# The voice that every video once had. It is offered only if the owner asks for it by name.
OVERUSED = re.compile(r"-ava(multilingual)?$")
OVERUSED_NAME = re.compile(r"\bava\b", re.IGNORECASE)
KEPT = "voice-cast.json"
TRIES = 2
SKILL_NAME = "ttsforfree"

PROMPT = """
Choose the voices of a short video. Each speaker below needs one voice of the list.

- Two speakers never share a voice, and a viewer who does not look must tell them apart: choose
  another gender, age, accent or character.
- The narrator is the voice of a whole series. Choose one that fits its stories and its mood, and
  sounds natural and alive when it tells a story. Never take a voice only because it is usual.
- The age, gender and temperament of a character come first, then the place where they live.
- If a speaker is a real person, never look for a voice that sounds like that person.
- A speaker with a voice in "now" keeps it, unless the owner's note asks for another one.
- Answer with the number of the voice, and say in one short plain sentence why it fits.
- You have no tools here, and the app makes the audio. From the advice below, use only what helps
  to choose a voice. The rules above win over it.
"""


class BadCast(Exception):
    """Claude did not choose usable voices. Another try usually works."""


def skill_rules() -> str:
    """The part of the skill about choosing a voice and about consent."""
    path = paths.SKILLS / SKILL_NAME / "SKILL.md"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise SkillError(f"The skill {SKILL_NAME} is missing: {path}") from error
    _, found, after = text.partition("\n## Rules\n")
    if not found:
        raise SkillError(f"The skill {SKILL_NAME} has no rules any more: {path}")
    return after.split("\n## ")[0].strip()


def choose_voices(
    job: Job, concept: Concept, lines: Sequence[Mapping[str, Any]], actors: Sequence[Actor]
) -> list[dict[str, str]]:
    """The speakers of the video, each with a voice. Claude is asked only if one has none."""
    speakers = _speakers(job, lines)
    others = _other_narrators(job, concept)
    actors = _offered(job, concept, actors, others, len(speakers))
    offered = {actor.name: actor for actor in actors}
    now = _voices_so_far(job, concept, speakers, offered)
    taken = list(now.values())
    settled = len(now) == len(speakers) and len(set(taken)) == len(taken)
    reasons = {name: "The same voice as before" for name in now}
    if job.feedback or not settled:
        with at_work(job, "casting", concept) as delivery:
            now, reasons = _ask(job, concept, speakers, lines, actors, now, others)
            said = [f"{x['name']}: {short(now[x['id']])}. {reasons[x['id']]}" for x in speakers]
            delivery.says(" ".join(said))
    return [
        {**person, "voice": now[person["id"]], "why": reasons[person["id"]]}
        | {name: getattr(offered[now[person["id"]]], name) for name in ("gender", "about", "key")}
        for person in speakers
    ]


def short(voice: str) -> str:
    """The name of a voice without what all of them have in common."""
    return " ".join(voice.replace("(Natural)", "").removesuffix("Neural").split())


def remember(job: Job, concept: Concept, cast: Sequence[Mapping[str, str]]) -> None:
    """Keeps the voices of those who come back in other videos."""
    path = _kept_file(job)
    kept = _read(path)
    back = _recurring(concept)
    mine = {
        person["id"]: {"voice": person["voice"], "key": person["key"]}
        for person in cast
        if person["id"] in back
    }
    kept[concept.id] = kept.get(concept.id, {}) | mine
    new = path.with_suffix(".new")
    new.write_text(json.dumps(kept, ensure_ascii=False, indent=2), encoding="utf-8")
    new.replace(path)


def _speakers(job: Job, lines: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    known = {person["id"]: person for person in job.results["script"].get("characters", [])}
    known[NARRATOR] = NARRATOR_IS
    used = dict.fromkeys(speaker(line) for line in lines)
    return [{key: known[name][key] for key in NARRATOR_IS} for name in used]


def _recurring(concept: Concept) -> set[str]:
    if concept.universe is None:
        return {NARRATOR}
    found = concept.universe.folder.glob("characters/*.json")
    return {NARRATOR, *(path.stem.replace("-", "_") for path in found)}


def _voices_so_far(job: Job, concept: Concept, speakers, offered) -> dict[str, str]:
    """From the last try of this video, or else from the other videos of the concept."""
    last = job.history[-1].get("cast", []) if job.history else []
    before = {person["id"]: person for person in last}
    kept = _read(_kept_file(job)).get(concept.id, {})
    now = {}
    for person in speakers:
        name, old = person["id"], before.get(person["id"])
        same = old and all(old[key] == person[key] for key in NARRATOR_IS)
        voice = _find(old if same else _as_kept(kept.get(name)), offered.values())
        if voice:
            now[name] = voice
    return now


def _as_kept(found: Any) -> Mapping[str, str]:
    """The first versions only kept the name."""
    return found if isinstance(found, dict) else {"voice": found or ""}


def _find(kept: Mapping[str, str], actors: Iterable[Actor]) -> str | None:
    """The same voice, also if it is now another service that speaks."""
    key = kept.get("key")
    for actor in actors:
        if actor.name == kept.get("voice") or (key and actor.key == key):
            return actor.name
    return None


def _other_narrators(job: Job, concept: Concept) -> list[Mapping[str, str]]:
    found = _read(_kept_file(job))
    return [
        _as_kept(cast[NARRATOR])
        for series, cast in found.items()
        if series != concept.id and isinstance(cast, dict) and NARRATOR in cast
    ]


def _offered(
    job: Job, concept: Concept, actors: Sequence[Actor], others: Sequence[Mapping], speakers: int
) -> list[Actor]:
    """Leaves out the overused voice, unless Claude chose it before or the owner names it."""
    mine = _as_kept(_read(_kept_file(job)).get(concept.id, {}).get(NARRATOR))
    if mine.get("key") and OVERUSED.search(mine["key"]):
        return [*actors]
    if job.feedback and OVERUSED_NAME.search(job.feedback):
        return [*actors]
    left = [actor for actor in actors if not OVERUSED.search(actor.key)]
    return left if len(left) >= speakers + len(others) else [*actors]


def _ask(job: Job, concept: Concept, speakers, lines, actors, now, others):
    numbers = {actor.name: number for number, actor in enumerate(actors, 1)}
    parts = [PROMPT, concept.world(universe.WRITING), "ADVICE", skill_rules(), "", "SPEAKERS"]
    for person in speakers:
        voice = f" Now: {numbers[now[person['id']]]}" if person["id"] in now else ""
        parts.append(f"- {person['id']}: {person['name']}. {person['who']}.{voice}")
    parts += ["", "THE SCRIPT"]
    parts += [f"- {speaker(line)}: {line['spoken']}" for line in lines]
    parts += ["", "VOICES"]
    parts += [f"{numbers[a.name]}. {short(a.name)}, {a.gender}, {a.about}" for a in actors]
    # A narrator of this series from before stays, whatever the other series have.
    taken = {name for kept in others if (name := _find(kept, actors))} - {now.get(NARRATOR)}
    if len(actors) - len(taken) < len(speakers):
        taken = set()
    if taken and any(person["id"] == NARRATOR for person in speakers):
        listed = ", ".join(str(numbers[name]) for name in sorted(taken))
        parts.append(f"These tell another series, so never give them to the narrator: {listed}")
    parts += ["", for_prompt(job.lessons)]
    if job.feedback:
        parts.append(f"The owner heard the last version and says:\n{job.feedback}\n")
    names = [person["id"] for person in speakers]
    choice = fields({"speaker": one_of(names), "voice": {"type": "integer"}, "why": TEXT})
    question = base = "\n".join(parts)
    for _ in range(TRIES):
        answer = job.modules.claude.ask(question, fields({"voices": list_of(choice)}))
        chosen, reasons, problem = _check(answer, names, actors, taken)
        if not problem:
            return chosen, reasons
        question = f"{base}\nYour last answer:\n{json.dumps(answer)}\nCorrect this: {problem}"
    raise BadCast(f"The voices could not be chosen. {problem} Try again")


def _check(answer: Any, names: Sequence[str], actors: Sequence[Actor], taken: set[str]):
    chosen, reasons = {}, {}
    try:
        for item in answer["voices"]:
            number = item["voice"]
            if type(number) is not int or not 1 <= number <= len(actors):
                return {}, {}, f"There is no voice {number}."
            chosen[item["speaker"]] = actors[number - 1].name
            reasons[item["speaker"]] = " ".join(item["why"].split())
    except (KeyError, TypeError, AttributeError) as error:
        raise BadCast("Claude's choice of voices is incomplete. Try again") from error
    if set(chosen) != set(names) or len(answer["voices"]) != len(names):
        return {}, {}, f"Give exactly one voice to each of: {', '.join(names)}."
    if len(set(chosen.values())) < len(names):
        return {}, {}, "Two speakers have the same voice."
    if chosen.get(NARRATOR) in taken:
        return {}, {}, "This narrator already tells another series. Choose another voice."
    return chosen, reasons, ""


def _kept_file(job: Job) -> Path:
    return job.folder.parents[3] / KEPT  # the attempt is in data/videos/<video>/voice/<number>


def _read(path: Path) -> dict[str, dict[str, Any]]:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return {}  # never kept, or damaged: the voices are chosen again
    return found if isinstance(found, dict) else {}
