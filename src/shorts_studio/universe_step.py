"""The universe step: Claude proposes the world of a series, and the owner approves it once.

It runs in the first video of a concept that has no universe. Claude only writes the records. The
script of the universe-architect skill checks them, and `install` copies the approved universe to
`universes/`, where all later videos find it.
"""

import json
import re
import shutil
import tempfile
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any

from shorts_studio import universe_tool
from shorts_studio.concepts import Concept, universe_id
from shorts_studio.lessons import for_prompt
from shorts_studio.schemas import TEXT, fields, list_of, one_of
from shorts_studio.skill_log import at_work
from shorts_studio.universe import LOOK, Look
from shorts_studio.universe_tool import SKILL
from shorts_studio.worker import Job

STEP = "universe"
DRAFTS = 3
OTHERS = 2  # directions that Claude compared and did not choose
PAGES = (
    "universe-identity",
    "visual-language",
    "environment-design",
    "character-design",
    "motion-identity",
    "sound-identity",
    "narrative-identity",
    "consistency-validation",
)
SCHEMA = "schemas/universe.schema.json"
TEMPLATE = "templates/universe.json"
ENTITIES = {"characters": "character", "locations": "location", "objects": "object"}
FILES = (SCHEMA, TEMPLATE, *(f"templates/{name}.json" for name in ENTITIES.values()))

PROMPT = f"""
You are the creative director of a series of short vertical videos. Create its universe: the rules
that make every video recognizable, whatever its story. The guides below explain how.

- The universe is for the whole series, not for one video.
- Compare three directions with different laws, throw away the obvious one, and choose the best by
  yourself. Give the universe of that one, and only a few words about the {OTHERS} others.
- "universe" is the complete record as JSON text, in the form of the template. Replace every TODO.
  Where the series does not use a part, write {{"applies": false, "reason": "..."}}.
- Decide, don't describe: numbers, hex colors and yes or no questions that a reviewer can fail.
- 3 to 7 essential anchors, in at least two domains, and at least 3 variables, so that the tenth
  video can still surprise. An anchor must be possible in every video of the series.
- Everything is built with code in Blender (EEVEE, a graphics card with 6 GB). No image or video
  model is used. Every rule must be possible to model, to light or to move, and quick to render.
- The pictures hold no text: captions are added later. The series has no music and no sound
  effects, so for sound only decide how a narrator speaks, or say that it does not apply.
- The look and the style guide of the series win over the guides. The universe adds to them and
  never contradicts them. Only a wish of the owner, at the end, wins over them.
- You have no tools here. The app saves the records and runs the commands that the guides name.
- "why" tells the owner in two or three plain sentences what viewers will recognize. Use plain
  English everywhere.
"""
REAL_EVENTS = """
THIS SERIES IS ABOUT REAL EVENTS, and viewers believe what they see. The universe only decides how
events are shown and told: light, colors, camera, movement, tone, visual motifs. It never says what
happened, who was there or what a place contained, and it adds nothing unreal to history. Name no
person, place, date or event. "records" must be an empty list.
"""
INVENTED = """
"records" holds the few characters, places and objects that come back in every video, each as JSON
text in the form of its template. Leave it empty if the stories bring their own.
"""
WISH = """
THE OWNER ASKED FOR THIS. It wins over the look, the style guide and the refused universe. Never
keep something that goes against it, and never do only half of it. Only the rules about real
events, violence, texts in the picture and what Blender can build still win. Change what it needs,
and keep the rest unless they want something else entirely:
{wish}

"new_look" says whether this wish changes the style of the series, such as cartoon instead of
realistic, or other shapes, materials or people than the look and the style guide describe.

- If it does, "changed" is true. The later steps then use your "look" and "guide" instead of the
  ones above, so write both again, complete and without anything that goes against the wish. "look"
  is one sentence. "guide" has the same headings as the style guide above, in Markdown.
- "style" is the kind of people that the 3D kit starts from: "stylized" is a cartoon, "realistic"
  is a real human body. Choose the one closest to the wish.
- If the look and the style guide can stay as they are, "changed" is false and the texts are empty.
"""


class BadUniverse(Exception):
    """Claude did not manage to follow the rules. Another try usually works."""


def propose_universe(job: Job, concept: Concept) -> dict[str, Any]:
    if concept.universe is not None:  # made by an earlier video, or by hand
        folder = concept.universe.folder
        return _result(folder, "This universe already exists, so nothing was changed.", [], [])
    universe_tool.check_node()  # before a long question to Claude
    with at_work(job, "world", concept) as delivery:
        result = _propose(job, concept)
        delivery.says(f"“{result['name']}”: {result['law']}")
    return result


def _propose(job: Job, concept: Concept) -> dict[str, Any]:
    # A style that the owner asked for earlier stays, whatever they ask for now.
    look = _earlier_look(job)
    if look:
        concept = concept.with_look(look)
    base = _prompt(job, concept)
    prompt, problems = base, []
    for draft in range(1, DRAFTS + 1):
        answer = job.modules.claude.ask(prompt, _schema(concept if job.feedback else None))
        folder = job.folder / f"draft-{draft}" / universe_id(concept.id)
        problems = _write(folder, answer, real_events=concept.real_events)
        advice: list[str] = []
        wanted = _new_look(answer) or look
        if wanted and not all(text.strip() for text in asdict(wanted).values()):
            problems.append("new_look is changed, so its look and its guide cannot be empty")
        if not problems:
            problems, advice = universe_tool.check(folder)
        if not problems:
            universe_tool.publish(folder, f"First version, made for {concept.name}")
            result = _result(folder, answer["why"], answer["others"], advice)
            if wanted is None:
                return result
            saved = asdict(wanted)
            (folder / LOOK).write_text(
                json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            return result | {"new_look": saved}
        parts = [base, "Your last draft:", answer["universe"]]
        parts += [json.dumps(answer["records"], ensure_ascii=False)]
        if "new_look" in answer:
            parts += [json.dumps(answer["new_look"], ensure_ascii=False)]
        parts += ["Correct these problems, and give everything again:"]
        prompt = "\n".join([*parts, *(f"- {problem}" for problem in problems)])
    raise BadUniverse(f"The universe still breaks a rule: {problems[0]}. Try again")


def _earlier_look(job: Job) -> Look | None:
    earlier = job.history[-1].get("new_look") if job.history else None
    return Look(**earlier) if earlier else None


def _new_look(answer: Mapping[str, Any]) -> Look | None:
    given = answer.get("new_look")
    if not given or not given["changed"]:
        return None
    return Look(given["style"], given["look"], given["guide"])


def _write(folder: Path, answer: Mapping[str, Any], real_events: bool) -> list[str]:
    """Saves the records for the skill's script, or says what is wrong with them."""
    universe = _record(answer["universe"])
    if universe is None:
        return ["universe is not a JSON object"]
    # Only the app and the script decide these.
    universe |= {"format": "universe/1", "id": folder.name, "version": "0.1.0"}
    universe |= {"status": "approved"}
    files = {"universe.json": universe}
    if real_events and answer["records"]:
        return ["This series is about real events, so records must be empty"]
    for given in answer["records"]:
        name, record = f"{given['kind']}/{given['id']}", _record(given["json"])
        if given["kind"] not in ENTITIES or not re.fullmatch(r"[a-z][a-z0-9-]*", given["id"]):
            return [f"{name} needs an id with only small letters, digits and dashes"]
        if record is None:
            return [f"{name} is not a JSON object"]
        files[f"{name}.json"] = record | {"id": given["id"], "status": "approved"}
    for name, record in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return []


def _record(text: str) -> dict[str, Any] | None:
    try:
        found = json.loads(text)
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


def _result(folder: Path, why: str, others: list[dict], advice: list[str]) -> dict[str, Any]:
    """What the owner sees, and where the universe is. The script has checked these fields."""
    universe = json.loads((folder / "universe.json").read_text(encoding="utf-8"))
    anchors = universe["anchors"].values()
    palette = universe["visual"].get("color", {}).get("palette", {})
    return {
        "folder": str(folder.resolve()),
        "name": universe["name"],
        "version": universe["version"],
        "premise": universe["identity"]["premise"],
        "law": universe["identity"]["concept"],
        "style": universe["visual"].get("style", ""),
        "why": why,
        "anchors": [anchor["rule"] for anchor in anchors if anchor["level"] == "essential"],
        "free": [variable["rule"] for variable in universe["variables"].values()],
        "palette": [
            {"name": name, "hex": color["hex"], "role": color["role"]}
            for name, color in palette.items()
        ],
        "never": [ban["rule"] for ban in universe["forbidden"].values()],
        "others": others,
        "advice": advice,
    }


def install(output: Mapping[str, Any], concept: Concept, universes: Path) -> None:
    """Copies an approved universe to its place. One that is already there is never replaced."""
    target = universes / universe_id(concept.id)
    if concept.universe is not None or target.exists():
        return
    universes.mkdir(parents=True, exist_ok=True)
    # Somewhere else first, so that a cut copy is never used.
    waiting = Path(tempfile.mkdtemp(prefix=".new-", dir=universes))
    try:
        shutil.copytree(output["folder"], waiting / target.name)
        (waiting / target.name).replace(target)
    finally:
        shutil.rmtree(waiting, ignore_errors=True)


# --- The question to Claude -------------------------------------------------------------------


def _prompt(job: Job, concept: Concept) -> str:
    real_events = concept.real_events
    kit = concept.kit
    parts = [
        PROMPT,
        REAL_EVENTS if real_events else INVENTED,
        f"THE SERIES: {concept.name}\n{concept.summary}",
        f"Each video lasts {concept.shortest} to {concept.longest} seconds,"
        f" {concept.width} x {concept.height} pixels.",
        "It has a narrator." if "voice" in concept.steps else "It has no narrator.",
        f"The theme of its first video, only as an example: {job.project.theme}\n",
        concept.style_guide,
        "WHAT THE 3D PARTS CAN SHOW TODAY. More can be built with code.",
        *(f"- Place: {place.description}" for place in kit.places.values()),
        *(f"- Model: {model.description}" for model in kit.models.values()),
        *(f"- Light: {light}" for light in kit.lights.values()),
        "\nGUIDES",
        SKILL.pages(PAGES),
        f"THE TEMPLATE OF THE UNIVERSE\n{SKILL.file(TEMPLATE)}",
    ]
    if not real_events:
        for kind, name in ENTITIES.items():
            parts.append(f"THE TEMPLATE OF {kind}\n{SKILL.file(f'templates/{name}.json')}")
    parts += [f"THE SCHEMA THAT THE RECORDS MUST FOLLOW\n{SKILL.file(SCHEMA)}"]
    parts.append(for_prompt(job.lessons))
    if job.feedback:
        if job.history:
            parts.append(f"The owner refused this universe:\n{_last(job.history[-1])}\n")
        parts.append(WISH.format(wish=job.feedback))
    return "\n".join(parts)


def _last(output: Mapping[str, Any]) -> str:
    """The records that the owner refused, or what the page showed if the files are gone."""
    folder = Path(output["folder"])
    names = ["universe.json"]
    names += [f"{kind}/*.json" for kind in ENTITIES]
    texts = [
        f"{path.relative_to(folder).as_posix()}\n{path.read_text(encoding='utf-8')}"
        for name in names
        for path in sorted(folder.glob(name))
    ]
    return "\n".join(texts) or json.dumps(output, ensure_ascii=False)


def _schema(restyled: Concept | None) -> dict[str, Any]:
    """The format of the answer. After a wish of the owner, `restyled` may get another look."""
    record = fields({"kind": one_of(ENTITIES), "id": TEXT, "json": TEXT})
    other = fields({"name": TEXT, "law": TEXT, "why_not": TEXT})
    answer = {"universe": TEXT, "records": list_of(record), "why": TEXT, "others": list_of(other)}
    if restyled:
        style = one_of(restyled.styles or [restyled.style])
        look = {"changed": {"type": "boolean"}, "style": style, "look": TEXT, "guide": TEXT}
        answer["new_look"] = fields(look)
    return fields(answer)
