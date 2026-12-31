"""Claude chooses a voice for the narrator and for each character.

The ttsforfree skill says how to choose. The code checks every name, and speaks. A narrator keeps
the same voice in every video of a concept, and so does a character of its universe.
"""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from shorts_studio import paths, universe
from shorts_studio.concepts import Concept
from shorts_studio.lessons import for_prompt
from shorts_studio.modules import Actor
from shorts_studio.schemas import TEXT, fields, list_of, one_of
from shorts_studio.skill_log import at_work
from shorts_studio.skills import SkillError
from shorts_studio.worker import Job

NARRATOR = "narrator"
NARRATOR_IS = {"id": NARRATOR, "name": "Narrator", "who": "Tells the story"}
FIRST_NARRATORS = ("AvaMultilingual (Natural)", "Ava (Natural)")  # chosen by the owner by ear
KEPT = "voice-cast.json"
TRIES = 2
SKILL_NAME = "ttsforfree"

PROMPT = """
Choose the voices of a short video. Each speaker below needs one voice of the list.

- Two speakers never share a voice, and a viewer who does not look must tell them apart: choose
  another gender, age, accent or character.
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
    offered = {actor.name: actor for actor in actors}
    now = _voices_so_far(job, concept, speakers, offered)
    taken = list(now.values())
    settled = len(now) == len(speakers) and len(set(taken)) == len(taken)
    reasons = {name: "The same voice as before" for name in now}
    if job.feedback or not settled:
        with at_work(job, "casting", concept) as delivery:
            now, reasons = _ask(job, concept, speakers, lines, actors, now)
            said = [f"{x['name']}: {short(now[x['id']])}. {reasons[x['id']]}" for x in speakers]
            delivery.says(" ".join(said))
    return [
        {**speaker, "voice": now[speaker["id"]], "why": reasons[speaker["id"]]}
        | {name: getattr(offered[now[speaker["id"]]], name) for name in ("gender", "about")}
        for speaker in speakers
    ]


def short(voice: str) -> str:
    """The name of a voice without what all of them have in common."""
    return " ".join(voice.replace("(Natural)", "").split())


def remember(job: Job, concept: Concept, cast: Sequence[Mapping[str, str]]) -> None:
    """Keeps the voices of those who come back in other videos."""
    path = _kept_file(job)
    kept = _read(path)
    back = _recurring(concept)
    mine = {person["id"]: person["voice"] for person in cast if person["id"] in back}
    kept[concept.id] = kept.get(concept.id, {}) | mine
    new = path.with_suffix(".new")
    new.write_text(json.dumps(kept, ensure_ascii=False, indent=2), encoding="utf-8")
    new.replace(path)


def _speakers(job: Job, lines: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    known = {person["id"]: person for person in job.results["script"].get("characters", [])}
    known[NARRATOR] = NARRATOR_IS
    used = dict.fromkeys(line.get("speaker", NARRATOR) for line in lines)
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
    for speaker in speakers:
        name, old = speaker["id"], before.get(speaker["id"])
        same = old and all(old[key] == speaker[key] for key in NARRATOR_IS)
        voice = old["voice"] if same else kept.get(name)
        if voice not in offered and name == NARRATOR:
            firsts = (v for start in FIRST_NARRATORS for v in offered if v.startswith(start))
            voice = next(firsts, None)
        if voice in offered:
            now[name] = voice
    return now


def _ask(job: Job, concept: Concept, speakers, lines, actors, now):
    numbers = {actor.name: number for number, actor in enumerate(actors, 1)}
    parts = [PROMPT, concept.world(universe.WRITING), "ADVICE", skill_rules(), "", "SPEAKERS"]
    for speaker in speakers:
        voice = f" Now: {numbers[now[speaker['id']]]}" if speaker["id"] in now else ""
        parts.append(f"- {speaker['id']}: {speaker['name']}. {speaker['who']}.{voice}")
    parts += ["", "THE SCRIPT"]
    parts += [f"- {line.get('speaker', NARRATOR)}: {line['spoken']}" for line in lines]
    parts += ["", "VOICES"]
    parts += [f"{numbers[a.name]}. {short(a.name)}, {a.gender}, {a.about}" for a in actors]
    parts += ["", for_prompt(job.lessons)]
    if job.feedback:
        parts.append(f"The owner heard the last version and says:\n{job.feedback}\n")
    names = [speaker["id"] for speaker in speakers]
    choice = fields({"speaker": one_of(names), "voice": {"type": "integer"}, "why": TEXT})
    question = base = "\n".join(parts)
    for _ in range(TRIES):
        answer = job.modules.claude.ask(question, fields({"voices": list_of(choice)}))
        chosen, reasons, problem = _check(answer, names, actors)
        if not problem:
            return chosen, reasons
        question = f"{base}\nYour last answer:\n{json.dumps(answer)}\nCorrect this: {problem}"
    raise BadCast(f"The voices could not be chosen. {problem} Try again")


def _check(answer: Any, names: Sequence[str], actors: Sequence[Actor]):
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
    return chosen, reasons, ""


def _kept_file(job: Job) -> Path:
    return job.folder.parents[3] / KEPT  # the attempt is in data/videos/<video>/voice/<number>


def _read(path: Path) -> dict[str, dict[str, str]]:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return {}  # never kept, or damaged: the voices are chosen again
    return found if isinstance(found, dict) else {}
