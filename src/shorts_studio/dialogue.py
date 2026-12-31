"""Who speaks each line of a script, and what each step must know about it.

Only for a concept with `dialogue = true`. An older script has no speakers: then the narrator says
everything, and no prompt changes, so finished work is not done again.
"""

import re
from collections.abc import Mapping, Sequence
from typing import Any

NARRATOR = "narrator"
MOST_CHARACTERS = 2  # besides the narrator, in one video
SHORTEST_TALK = 0.1  # seconds; less than this in a shot is not worth a movement

FOR_SHOTS = """
WHO SPEAKS

- Some lines are said by a character, whose id stands before the line. Everything else is the
  narrator, whom nobody ever sees.
- Use exactly this id in "cast". While a character speaks, at least one shot shows them, with the
  face visible, and that shot is where they speak. Another shot of the same line may show who
  listens.
- Nobody else seems to speak in a shot where a character does. While the narrator speaks, nobody
  in the picture seems to speak.
"""

FOR_ARTIST = """WHO SPEAKS

- "speech" of a shot in `plan.json` says who talks, and from which second to which second of that
  shot. Their mouth opens and closes with the words, four to six times a second and never evenly,
  and is closed before and after. The jaw, the brows and a gesture go with it.
- If a face has no mouth that can open, build one. Everyone else keeps their mouth closed.
"""

FOR_DIRECTOR = """
WHO SPEAKS. In each strip, only this person may seem to talk, and the viewer must see it. A closed
mouth during the whole talk, or somebody else who seems to talk, is a fault of "motion".
"""


def speaker(line: Mapping[str, Any]) -> str:
    return line.get("speaker") or NARRATOR


def speakers(script: Mapping[str, Any]) -> dict[str, str]:
    """The character of each line that the narrator does not say."""
    return {
        line["id"]: speaker(line)
        for line in script.get("lines", [])
        if line["spoken"] and speaker(line) != NARRATOR
    }


def spoken_text(script: Mapping[str, Any]) -> str:
    """The words of the video, with the name of each character before theirs."""
    names = {person["id"]: person["name"] for person in script.get("characters", [])}
    return "\n".join(
        f"{names[speaker(line)]}: {line['spoken']}" if speaker(line) in names else line["spoken"]
        for line in script["lines"]
    )


def character_problems(
    characters: Sequence[Mapping[str, str]], lines: Sequence[Mapping[str, Any]], taken: set[str]
) -> list[str]:
    """`taken` has the names that mean something else in the pictures, such as a spot."""
    ids = [person["id"] for person in characters]
    said = {speaker(line) for line in lines if line["spoken"]}
    problems = []
    if len(ids) > MOST_CHARACTERS:
        problems.append(f"There are {len(ids)} characters; at most {MOST_CHARACTERS} may speak.")
    if len(set(ids)) < len(ids):
        problems.append("Two characters have the same id.")
    for person in characters:
        name = person["id"]
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,30}", name):
            problems.append(f'The id "{name}" may only have small letters, digits and _.')
        if name in taken | {NARRATOR, "camera"}:
            problems.append(f'The id "{name}" already means something else. Choose another one.')
        if not person["name"] or not person["who"]:
            problems.append(f'"characters" does not say who "{name}" is.')
        if name not in said:
            problems.append(f'"{name}" never speaks, so leave them out of "characters".')
    problems += [
        f'"{name}" speaks, but is not in "characters".' for name in sorted(said - {NARRATOR, *ids})
    ]
    return problems


def speech(
    said_by: Mapping[str, str],
    lines: Mapping[str, Sequence[Mapping[str, Any]]],
    start: float,
    end: float,
) -> list[dict[str, Any]]:
    """Who talks in a shot, in seconds from its beginning."""
    talks = []
    for line, who in said_by.items():
        if not lines.get(line):
            continue
        begin, stop = max(start, lines[line][0]["start"]), min(end, lines[line][-1]["end"])
        if stop - begin >= SHORTEST_TALK:
            times = {"from": round(begin - start, 2), "to": round(stop - start, 2)}
            talks.append({"who": who} | times)
    return talks


def is_in(plan: Mapping[str, Any]) -> bool:
    return any(shot.get("speech") for shot in plan["shots"])


def for_artist(plan: Mapping[str, Any]) -> list[str]:
    return [FOR_ARTIST] if is_in(plan) else []


def for_director(plan: Mapping[str, Any]) -> list[str]:
    if not is_in(plan):
        return []
    return [
        FOR_DIRECTOR,
        *(
            f"- {shot['name']}: {talk['who']} talks from {talk['from']:.1f} to {talk['to']:.1f} s"
            for shot in plan["shots"]
            for talk in shot.get("speech", [])
        ),
    ]
