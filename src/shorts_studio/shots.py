"""Plans the shots: what the viewer sees while the voice speaks.

Claude chooses from the concept's kit, the code checks every name, and the lengths come from the
recorded voice.
"""

import json
import logging
import re
from collections.abc import Mapping, Sequence
from typing import Any

from shorts_studio import dialogue, motion, parts, shot_review, storytelling, universe
from shorts_studio.camera import FRAMINGS, HEIGHTS, MOVES
from shorts_studio.concepts import Concept
from shorts_studio.kit import Kit
from shorts_studio.lessons import for_prompt, request
from shorts_studio.modules import FRAMES_PER_SECOND
from shorts_studio.schemas import TEXT, fields, list_of, one_of
from shorts_studio.skill_log import at_work
from shorts_studio.worker import Job

log = logging.getLogger(__name__)

DRAFTS = 3
DRAFTS_AFTER_REVIEW = 2
MOST_SHOTS = 14
MOST_MODELS = 6  # in one shot, for the graphics card
SHORTEST, LONGEST = 1.0, 6.0  # seconds
PLANNED = ("line", "word", "what", "why", "set", "place", "light", "camera", "cast")  # by Claude
ENDING = 1.0  # seconds that the last picture stays after the voice, if the concept has room

RULES = f"""
Rules:

- Use only the names of the kit below. If the story really needs something else, use the closest
  thing in the kit, and describe what you missed in "missing". Leave it empty if nothing is.
- "cast" gives each person or thing a short id, such as "engineer", used in all shots. Two people
  may use the same model.
- A shot starts at a word of the narration and lasts until the next shot starts. Give the line and
  the number of the word. The first shot starts at the first word of the first line. A shot may
  cover several lines, and a long line may have two shots.
- Each shot lasts {SHORTEST:.0f} to {LONGEST:.0f} seconds; the time of each word is given. At most
  {MOST_SHOTS} shots, and at most {MOST_MODELS} members of the cast in each.
- For each member of the cast in a shot: the spot where it is, its action, what it faces ("camera",
  a spot of the place, or an id in the shot) and, only if it changes place, the spot it goes to;
  otherwise leave "goes_to" empty. Two of them never start at the same spot.
- Things that belong to one spot of a place, such as a door, are in every shot of that place,
  even when the camera does not look at them. Otherwise they would disappear.
- The camera's target is an id in the shot, or a spot of the place.
- People and things stay where the last shot left them, unless time has passed.
- Two shots in a row must not have the same place, framing, height and target.
- Show nothing that the facts contradict. Never show wounds, blood, bodies or killing.
- "what" says in one plain sentence what the viewer sees. It never appears in the video.
- "why" tells the owner of the app, in one short plain sentence, why you chose this picture and this
  camera for this moment.
"""


# Only for a kit without a time and a country.
NEUTRAL = """
THE KIT IS NEUTRAL

It shows no time and no country: only positions, movements, light and sizes. Never plan a story
around it. Plan what really happened where it really happened, and say what must be built.

- "setting" says where and when the pictures happen. "country" is the two capital letters of the
  country in which the place lies today, such as "GB", and "town" its English name. Leave the town
  empty outside towns, and both empty if there is no country, such as at sea. "first_year" and
  "last_year" are the years that the pictures show, often the same one. Years BC are negative.
- "sets" has every real place of the story, each with a short id, such as "roof", and "what": which
  place it is, in which town and year, and its shape, size, materials and objects, as far as the
  facts allow. Do not invent what they do not support: say "plain" instead. Each shot names its
  "set", and the "place" of the kit whose spots and light fit it. A set always uses the same place.
- "who" says what each person or thing of the cast really is, in the same way: for a person the
  age, build, hair and clothes of the time; for a thing the shape, size, materials and wear.
- In "what" of a shot, name the real place and things, never the blocks of the kit.
"""

# Only if Claude builds the scenes with its own code.
ARTIST = """
THE 3D ARTIST

The kit is only the start: after you, a 3D artist gives every person a different face, age, hair
and clothes, and builds movements, objects and places that the kit does not have.

- Plan the story as the viewer should see it. In each shot, choose the closest action of the kit,
  and say in "what" what the person really does: sits, turns, speaks with one hand, takes hold.
- Something moves in every shot, for a reason. Nobody only stands there, unless the story needs it.
- In "who", say how to recognize each person: age, build, hair, clothes, as far as the facts allow.
- In "missing", order what must be built, the most important first, with the shots that need it.
"""


class BadShots(Exception):
    """Claude did not manage to follow the rules. Another try usually works."""


def plan_shots(job: Job, concept: Concept) -> Any:
    if "voice" not in job.results:
        raise NotImplementedError("Shots for a concept without a voice are not built yet")
    lines, length = _times(job, concept)
    base = _prompt(job, concept, lines)
    with at_work(job, "shots", concept) as delivery:
        plan = _good_plan(job, concept, base, lines, length, DRAFTS)
        delivery.says(_summary(plan))
    if notes := shot_review.judge(job, concept, plan, base):
        question = _again(base, plan, notes)
        try:
            with at_work(job, "shots", concept) as delivery:
                plan = _good_plan(job, concept, question, lines, length, DRAFTS_AFTER_REVIEW)
                delivery.says(f"Corrected after the review. {_summary(plan)}")
        except BadShots as error:
            log.warning("The art director's changes are not used: %s", error)
    return _result(plan, lines, length, _said_by(job)) | concept.style_mark


def correct_shots(
    job: Job, concept: Concept, plan: Mapping[str, Any], notes: Sequence[str]
) -> dict[str, Any]:
    """The shot list after the changes that the art director asks for. The rules stay the same."""
    lines, length = _times(job, concept)
    mine = {
        "cast": plan["cast"],
        "shots": [{name: shot.get(name, "") for name in PLANNED} for shot in plan["shots"]],
        "missing": plan["missing"],
        "sets": plan.get("sets", []),
        "setting": plan.get("setting"),
    }
    question = _again(_prompt(job, concept, lines), mine, notes)
    better = _good_plan(job, concept, question, lines, length, DRAFTS_AFTER_REVIEW)
    return _result(better, lines, length, _said_by(job)) | concept.style_mark


def _said_by(job: Job) -> dict[str, str]:
    """The character of each line that the narrator does not say."""
    return dialogue.speakers(job.results["script"])


def _times(job: Job, concept: Concept) -> tuple[dict[str, list[Mapping[str, Any]]], float]:
    """The words of each line, and the length of the video."""
    voice = job.results["voice"]
    length = min(max(concept.longest, voice["seconds"]), voice["seconds"] + ENDING)
    return words_by_line(voice["words"]), length


def _again(base: str, plan: Mapping[str, Any], notes: Sequence[str]) -> str:
    asked = "The art director asks for these changes. Keep what already works, and leave the other"
    asked += " shots exactly as they are:"
    return "\n".join(
        [base, "Your last plan:", json.dumps(plan), "", asked, *(f"- {note}" for note in notes)]
    )


def _summary(plan: Mapping[str, Any]) -> str:
    count = len(plan["shots"])
    text = f"{count} shot{'s' * (count != 1)}"
    if plan["missing"]:
        text += f". To build for this video: {' '.join(plan['missing'])}"
    return text


def _good_plan(
    job: Job, concept: Concept, base: str, lines, length: float, drafts: int
) -> dict[str, Any]:
    """A plan that follows the rules."""
    prompt, problems = base, []
    for _ in range(drafts):
        plan = _read(job.modules.claude.ask(prompt, _schema(concept.kit, list(lines))))
        problems = find_problems(plan, concept.kit, lines, length, _said_by(job))
        if not problems:
            return plan
        prompt = "\n".join(
            [
                base,
                "Your last plan:",
                json.dumps(plan),
                "",
                "Correct these problems:",
                *(f"- {problem}" for problem in problems),
            ]
        )
    raise BadShots(f"The shot list still breaks a rule. {problems[0]} Try again")


# --- Lengths ----------------------------------------------------------------------------------


def words_by_line(words: Sequence[Mapping[str, Any]]) -> dict[str, list[Mapping[str, Any]]]:
    lines: dict[str, list[Mapping[str, Any]]] = {}
    for word in words:
        lines.setdefault(word["line"], []).append(word)
    return lines


def cut_frames(
    starts: Sequence[tuple[str, int]], lines: Mapping[str, Sequence[Mapping[str, Any]]], length
) -> list[int]:
    """The frame where each shot starts, then the frame where the video ends.

    Cuts fall in the middle of the silence before a word. Counting in whole frames keeps the
    pictures and the voice together until the end.
    """
    words = [word for line in lines.values() for word in line]
    first = {line: sum(len(x) for x in list(lines.values())[:i]) for i, line in enumerate(lines)}
    cuts = [0]
    for line, word in starts[1:]:
        index = first[line] + word - 1
        cuts.append(_frame((words[index - 1]["end"] + words[index]["start"]) / 2))
    return [*cuts, _frame(length)]


def _frame(seconds: float) -> int:
    return round(seconds * FRAMES_PER_SECOND)


# --- The question to Claude -------------------------------------------------------------------


def _prompt(job: Job, concept: Concept, lines) -> str:
    story = job.results["idea"]["ideas"][job.choices["idea"]]
    script = job.results["script"]
    narration, said_by = [], _said_by(job)
    for line, words in lines.items():
        who = f" (said by {said_by[line]})" if line in said_by else ""
        shown = " ".join(f"{i}:{w['text']}({w['start']:.1f})" for i, w in enumerate(words, 1))
        narration.append(
            f"{line}{who}, {words[0]['start']:.1f} to {words[-1]['end']:.1f} s: {shown}"
        )
    facts = [f"- {fact['text']}" for fact in script["facts"].values()]
    asks = [
        concept.prompt(
            "shot_list", title=story["title"], end_point=story["end_point"], look=concept.look
        ),
        RULES,
        NEUTRAL if concept.kit.neutral else "",
        ARTIST if concept.claude_builds else "",
        *([dialogue.FOR_SHOTS, _characters(script)] if said_by else []),
        request(job),
        concept.style_guide,
        concept.world(universe.CAMERA),
        storytelling.for_shots(concept.real_events),
        motion.for_shots(),
        "KIT",
        _show_kit(concept.kit),
        "FACTS",
        *facts,
        "",
        "NARRATION, with the number and the start time of each word",
        *narration,
        f"The voice ends at {job.results['voice']['seconds']:.1f} s.",
        "",
    ]
    asks.append(for_prompt(job.lessons))
    if job.feedback:
        if job.history:
            before = {name: job.history[-1][name] for name in ("cast", "shots")}
            asks.append(
                "The last shot list, which the owner saw as pictures or as a video:\n"
                f"{json.dumps(before)}\n"
            )
        asks.append(f"The owner refused it. Change only what they ask for:\n{job.feedback}\n")
    return "\n".join(asks)


def _characters(script: Mapping[str, Any]) -> str:
    people = script["characters"]
    return "\n".join(f"- {who['id']}: {who['name']}. {who['who']}" for who in people) + "\n"


def _show_kit(kit: Kit) -> str:
    shown = ["Lights:", *_show_names(kit.lights)]
    for name, place in kit.places.items():
        shown += [f"Place {name}: {place.description}. Spots:", *_show_names(place.spots)]
        shown += [f"- {one} and {two} are too close for two people" for one, two in place.too_close]
    for name, model in kit.models.items():
        only = f" Only at: {', '.join(model.only_at)}." if model.only_at else ""
        shown += [f"Model {name}: {model.description}.{only} Actions:", *_show_names(model.actions)]
    for title, names in (("framing", FRAMINGS), ("height", HEIGHTS), ("move", MOVES)):
        shown += [f"Camera {title}:", *_show_names(names)]
    return "\n".join(shown) + "\n"


def _show_names(names: Mapping[str, str]) -> list[str]:
    return [f"  {name}: {meaning}" for name, meaning in names.items()]


def _schema(kit: Kit, lines: Sequence[str]) -> dict[str, Any]:
    spots = sorted({spot for place in kit.places.values() for spot in place.spots})
    actions = sorted({action for model in kit.models.values() for action in model.actions})
    member = {"id": TEXT, "spot": one_of(spots), "action": one_of(actions)}
    member |= {"faces": TEXT, "goes_to": one_of(["", *spots])}
    camera = {"framing": one_of(FRAMINGS), "height": one_of(HEIGHTS), "move": one_of(MOVES)}
    shot = {
        "line": one_of(lines),
        "word": {"type": "integer"},
        "what": TEXT,
        "why": TEXT,
        "place": one_of(kit.places),
        "light": one_of(kit.lights),
        "camera": fields(camera | {"target": TEXT}),
        "cast": list_of(fields(member)),
    }
    cast = fields({"id": TEXT, "model": one_of(kit.models), "who": TEXT})
    plan = {"cast": list_of(cast), "missing": list_of(TEXT)}
    if kit.neutral:
        shot["set"] = TEXT
        plan["sets"] = list_of(fields({"id": TEXT, "what": TEXT}))
        year = {"type": "integer"}
        setting = {"country": TEXT, "town": TEXT, "first_year": year, "last_year": year}
        plan["setting"] = fields(setting)
    return fields(plan | {"shots": list_of(fields(shot))})


# --- The rules that the code checks -----------------------------------------------------------


def _read(answer: Any) -> dict[str, Any]:
    """Keeps only the expected parts, so that nothing else can reach the 3D engine."""
    try:
        return {
            "cast": [
                {name: str(x[name]) for name in ("id", "model", "who")} for x in answer["cast"]
            ],
            "shots": [
                {
                    "line": str(shot["line"]),
                    "word": int(shot["word"]),
                    "what": str(shot["what"]).strip(),
                    "why": str(shot.get("why", "")).strip(),
                    "set": str(shot.get("set", "")),
                    "place": str(shot["place"]),
                    "light": str(shot["light"]),
                    "camera": {
                        name: str(shot["camera"][name])
                        for name in ("framing", "height", "move", "target")
                    },
                    "cast": [
                        {
                            name: str(member[name])
                            for name in ("id", "spot", "action", "faces", "goes_to")
                        }
                        for member in shot["cast"]
                    ],
                }
                for shot in answer["shots"]
            ],
            "missing": [str(text).strip() for text in answer["missing"] if str(text).strip()],
            "sets": [
                {name: str(item[name]).strip() for name in ("id", "what")}
                for item in answer.get("sets", [])
            ],
            "setting": _setting(answer.get("setting")),
        }
    except (KeyError, TypeError, ValueError) as error:
        raise BadShots("Claude's shot list is incomplete. Try again") from error


def _setting(given: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Where and when the story happens. A kit that is not neutral does not need it."""
    if given is None:
        return None
    texts = {name: " ".join(str(given[name]).split()) for name in ("country", "town")}
    return texts | {name: int(given[name]) for name in ("first_year", "last_year")}


def find_problems(
    plan: Mapping[str, Any],
    kit: Kit,
    lines,
    length: float,
    said_by: Mapping[str, str] | None = None,
) -> list[str]:
    problems = _cast_problems(plan["cast"], kit)
    shots = plan["shots"]
    if not 1 <= len(shots) <= MOST_SHOTS:
        problems.append(f"There are {len(shots)} shots; plan 1 to {MOST_SHOTS}.")
    wrong_lengths = _length_problems(shots, lines, length)
    problems += wrong_lengths
    if said_by and shots and not wrong_lengths:
        problems += _hidden_speakers(shots, lines, length, said_by)
    models = {member["id"]: member["model"] for member in plan["cast"]}
    for number, shot in enumerate(shots, 1):
        problems += [f"Shot {number} {text}" for text in _shot_problems(shot, models, kit)]
    problems += _missing_fixtures(shots, models, kit)
    if kit.neutral:
        problems += _set_problems(plan["sets"], shots)
        problems += parts.setting_problems(plan["setting"])
    for number, (one, two) in enumerate(zip(shots, shots[1:], strict=False), 2):
        if _view(one) == _view(two):
            problems.append(f"Shot {number} shows the same view as the shot before it.")
    return problems


def _hidden_speakers(shots, lines, length: float, said_by: Mapping[str, str]) -> list[str]:
    """A character who speaks must be seen, or the viewer does not know who it is."""
    cuts = cut_frames([(shot["line"], shot["word"]) for shot in shots], lines, length)
    problems = []
    for line, who in said_by.items():
        seen = any(
            who in {member["id"] for member in shot["cast"]}
            and dialogue.speech(
                {line: who}, lines, start / FRAMES_PER_SECOND, end / FRAMES_PER_SECOND
            )
            for shot, start, end in zip(shots, cuts, cuts[1:], strict=False)
        )
        if not seen:
            problems.append(f"{who} says {line}, but no shot shows {who} during it.")
    return problems


def _set_problems(sets: Sequence[Mapping[str, str]], shots) -> list[str]:
    """The real places, which the neutral kit cannot show, must be described."""
    known = {item["id"]: item["what"] for item in sets}
    problems = [
        f'"sets" does not say what "{name}" is.' for name, what in known.items() if not what
    ]
    places: dict[str, str] = {}
    for number, shot in enumerate(shots, 1):
        name = shot["set"]
        if name not in known:
            problems.append(f'Shot {number} happens in "{name}", which is not in "sets".')
        elif places.setdefault(name, shot["place"]) != shot["place"]:
            problems.append(f'Shot {number} puts the set "{name}" in another place of the kit.')
    return problems


def _missing_fixtures(shots, models: Mapping[str, str], kit: Kit) -> list[str]:
    """Things tied to a spot may not appear and disappear between shots of the same place."""
    fixtures: dict[str, set[str]] = {}
    for shot in shots:
        for member in shot["cast"]:
            model = kit.models.get(models.get(member["id"], ""))
            if model and model.only_at:
                fixtures.setdefault(shot["place"], set()).add(member["id"])
    return [
        f"Shot {number} is in {shot['place']}, so {name} must be in its cast."
        for number, shot in enumerate(shots, 1)
        for name in sorted(
            fixtures.get(shot["place"], set()) - {member["id"] for member in shot["cast"]}
        )
    ]


def _view(shot: Mapping[str, Any]) -> tuple[str, ...]:
    camera = shot["camera"]
    return shot.get("set", ""), shot["place"], camera["framing"], camera["height"], camera["target"]


def _cast_problems(cast: Sequence[Mapping[str, str]], kit: Kit) -> list[str]:
    problems, seen = [], set()
    every_spot = {spot for place in kit.places.values() for spot in place.spots}
    for member in cast:
        name = member["id"]
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,30}", name):
            problems.append(f'The id "{name}" may only have small letters, digits and _.')
        if name in seen:
            problems.append(f'The id "{name}" is given twice.')
        if name in every_spot or name == "camera":
            problems.append(f'The id "{name}" is already the name of something else.')
        if member["model"] not in kit.models:
            problems.append(f'The kit has no model "{member["model"]}".')
        seen.add(name)
    return problems


def _length_problems(shots: Sequence[Mapping[str, Any]], lines, length: float) -> list[str]:
    order = list(lines)
    starts = [(shot["line"], shot["word"]) for shot in shots]
    for number, (line, word) in enumerate(starts, 1):
        if line not in lines or not 1 <= word <= len(lines[line]):
            return [f"Shot {number} starts at a word that does not exist: {line}, word {word}."]
    positions = [(order.index(line), word) for line, word in starts]
    if positions and positions[0] != (0, 1):
        return ["Shot 1 must start at the first word of the first line."]
    if any(two <= one for one, two in zip(positions, positions[1:], strict=False)):
        return ["The shots do not follow the order of the narration."]
    if not starts:
        return []
    cuts = cut_frames(starts, lines, length)
    problems = []
    for number, (start, end) in enumerate(zip(cuts, cuts[1:], strict=False), 1):
        seconds = (end - start) / FRAMES_PER_SECOND
        if not SHORTEST <= seconds <= LONGEST:
            problems.append(
                f"Shot {number} lasts {seconds:.1f} seconds; it must last {SHORTEST:.0f} to"
                f" {LONGEST:.0f}."
            )
    return problems


def _shot_problems(shot: Mapping[str, Any], models: Mapping[str, str], kit: Kit) -> list[str]:
    problems = []
    if not shot["what"]:
        problems.append("does not say what the viewer sees.")
    if shot["light"] not in kit.lights:
        problems.append(f'uses a light that the kit does not have: "{shot["light"]}".')
    for name, known in (("framing", FRAMINGS), ("height", HEIGHTS), ("move", MOVES)):
        if shot["camera"][name] not in known:
            problems.append(f'has an unknown camera {name}: "{shot["camera"][name]}".')
    if shot["place"] not in kit.places:
        return [*problems, f'uses a place that the kit does not have: "{shot["place"]}".']

    spots = kit.places[shot["place"]].spots
    present = [member["id"] for member in shot["cast"]]
    if len(present) > MOST_MODELS:
        problems.append(f"has {len(present)} members of the cast; the most is {MOST_MODELS}.")
    if len(set(present)) < len(present):
        problems.append("has the same member of the cast twice.")
    where = [member["spot"] for member in shot["cast"]]
    if len(set(where)) < len(where):
        problems.append("puts two members of the cast at the same spot.")
    problems += _crowded(shot["cast"], models, kit, kit.places[shot["place"]].too_close)
    if shot["camera"]["target"] not in {*spots, *present}:
        problems.append(f'points the camera at "{shot["camera"]["target"]}", which is not there.')
    for member in shot["cast"]:
        problems += _member_problems(member, spots, present, models, kit)
    return problems


def _crowded(cast, models: Mapping[str, str], kit: Kit, too_close) -> list[str]:
    """People who would stand inside each other, at the start or at the end of the shot."""
    free = [m for m in cast if (kind := kit.models.get(models.get(m["id"], ""))) and kind.person]
    problems = []
    for one, two in too_close:
        for moment in ("start", "end"):
            at = {m["spot"] if moment == "start" else m["goes_to"] or m["spot"] for m in free}
            if {one, two} <= at:
                problems.append(f"has people at {one} and {two}, which are too close.")
                break
    return problems


def _member_problems(member, spots, present, models, kit: Kit) -> list[str]:
    name = member["id"]
    model = kit.models.get(models.get(name, ""))
    if model is None:
        return [f'uses "{name}", which is not in the cast.']
    problems = []
    if member["action"] not in model.actions:
        problems.append(f'asks {name} to "{member["action"]}", which its model cannot do.')
    for spot in filter(None, (member["spot"], member["goes_to"])):
        if spot not in spots:
            problems.append(f'puts {name} at "{spot}", which this place does not have.')
        elif model.only_at and spot not in model.only_at:
            problems.append(f"puts {name} at {spot}; it can only be at {', '.join(model.only_at)}.")
    if member["faces"] not in {"camera", *spots, *present} - {name}:
        problems.append(f'makes {name} face "{member["faces"]}", which is not there.')
    return problems


def _result(
    plan: Mapping[str, Any], lines, length: float, said_by: Mapping[str, str]
) -> dict[str, Any]:
    starts = [(shot["line"], shot["word"]) for shot in plan["shots"]]
    cuts = cut_frames(starts, lines, length)
    order = [(line, number) for line, words in lines.items() for number in range(1, len(words) + 1)]
    firsts = [*(order.index(start) for start in starts), len(order)]
    words = [word["text"] for line in lines.values() for word in line]
    shots = []
    for number, shot in enumerate(plan["shots"], 1):
        start, end = cuts[number - 1], cuts[number]
        said = " ".join(words[firsts[number - 1] : firsts[number]])
        present = {member["id"] for member in shot["cast"]}
        times = start / FRAMES_PER_SECOND, end / FRAMES_PER_SECOND
        talks = [talk for talk in dialogue.speech(said_by, lines, *times) if talk["who"] in present]
        shots.append(
            {
                "name": f"shot-{number:02}",
                "start": round(start / FRAMES_PER_SECOND, 3),
                "seconds": round((end - start) / FRAMES_PER_SECOND, 3),
                "frames": end - start,
                "said": said,  # for the dashboard only
                **{name: shot[name] for name in PLANNED},
            }
            | ({"speech": talks} if talks else {})
        )
    used = {member["id"] for shot in shots for member in shot["cast"]}
    return {
        "seconds": round(cuts[-1] / FRAMES_PER_SECOND, 3),
        "frames": cuts[-1],
        "cast": [member for member in plan["cast"] if member["id"] in used],
        "shots": shots,
        "missing": plan["missing"],
        "sets": plan["sets"],
        "setting": plan["setting"],
    }
