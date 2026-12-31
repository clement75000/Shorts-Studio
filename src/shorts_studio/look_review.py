"""The art director compares looks side by side, without knowing which one is the current one.

Scores change from one time to the next, even for the same pictures: a trial showed it. So all the
looks are judged together, twice, in another order, and the page says when the two results differ.
"""

import random
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from shorts_studio.concepts import Concept
from shorts_studio.lessons import for_prompt
from shorts_studio.scene_work import say
from shorts_studio.schemas import TEXT, fields, list_of, one_of
from shorts_studio.skill_log import at_work
from shorts_studio.universe import describe
from shorts_studio.video import make_strip
from shorts_studio.worker import Job

if TYPE_CHECKING:
    from shorts_studio.looks import Look

CRITERIA = {
    "quality": "does it look finished and professional?",
    "clarity": "is the subject read at once on a phone?",
    "fit": "does it suit the stories of this series, and the rules of its universe?",
    "originality": "would a viewer recognize the series among others?",
    "consistency": "do the scenes belong together, the close-up and the wide view too?",
}
TIMES = 2
WIDTH = 432  # of each scene in the picture that shows them side by side
ROUNDS = 2  # times that an answer may be asked again

PROMPT = """
You are the art director of a series of short vertical videos for phones. {count} looks are
proposed for it. Open each picture with Read, and look at all of them before you judge: {files}

Each picture shows the same scenes side by side. The people, things, places and cameras are the
same on purpose, so judge only the look. You do not know who made them, and none is favored.

- Give each look a score from 1 to 5 for each question. 5 could be in a finished film. 4 is good,
  and no fault is noticed. With 3, something feels cheap or wrong. With 2, the fault is seen first.
  1 does not work. Do not be kind: the weakest scene sets the score.
{criteria}
- "strong" and "weak": one plain sentence each about what is seen, for someone who knows nothing
  about 3D.
- "faults": only what a viewer would call a mistake, such as a white glare, a surface that looks
  like another material, a subject that is hard to see, a picture that is too dark, or one thing
  with two colors. Say in which scene, counted from the left, and what to do. A matter of taste is
  not a fault, and an empty list is a good answer.
- "ranking": all the looks, the best first. "why": two plain sentences that compare the first ones.
"""


def find_faults(job: Job, concept: Concept, looks: Sequence[Look]) -> dict[str, list[str]]:
    """What must be corrected before the owner sees the looks."""
    say(job, "The art director is looking for mistakes")
    judged = _judge(job, concept, looks, 0)["looks"]
    return {key: look["faults"] for key, look in judged.items()}


def rank(job: Job, concept: Concept, looks: Sequence[Look]) -> dict[str, Any]:
    """Judges twice, and joins the two results."""
    say(job, "The art director is comparing the looks")
    results = [_judge(job, concept, looks, time) for time in range(1, TIMES + 1)]
    places = {
        look.key: sum(result["ranking"].index(look.key) for result in results) for look in looks
    }
    both = {
        look.key: {
            "scores": {
                name: sum(r["looks"][look.key]["scores"][name] for r in results) / len(results)
                for name in CRITERIA
            },
            "strong": results[0]["looks"][look.key]["strong"],
            "weak": results[0]["looks"][look.key]["weak"],
        }
        for look in looks
    }
    # The same place in total: the better scores decide.
    order = sorted(places, key=lambda key: (places[key], -sum(both[key]["scores"].values())))
    # The words about the look that won, if one of the two results put it first.
    said = [result["why"] for result in results if result["ranking"][0] == order[0]]
    return {
        "looks": both,
        "order": order,
        "agree": len({result["ranking"][0] for result in results}) == 1,
        "why": (said or [results[0]["why"]])[0],
    }


def _judge(job: Job, concept: Concept, looks: Sequence[Look], time: int) -> dict[str, Any]:
    """One comparison. The looks get other names, in an order that changes each time."""
    mixed = [*looks]
    random.Random(f"{job.folder.name} {time}").shuffle(mixed)  # noqa: S311 - only an order
    names = {f"look-{number}": look for number, look in enumerate(mixed, 1)}
    folder = job.folder / "judged" / str(time)
    folder.mkdir(parents=True, exist_ok=True)
    for name, look in names.items():
        pictures = sorted(look.pictures(job).glob("*.png"))
        make_strip(pictures, folder / f"{name}.png", WIDTH, len(pictures))
    question = _prompt(job, concept, names, folder)
    with at_work(job, "look_ranking", concept) as delivery:
        for _ in range(ROUNDS):
            answer = job.modules.claude.look(folder, question, _schema([*names]))
            problem = _problem_of(answer, [*names])
            if not problem:
                break
            question += f"\nYour last answer cannot be used. {problem}\n"
        else:
            raise ValueError(f"The looks could not be compared. {problem}")
        by_name = {item["look"]: item for item in answer["looks"]}
        ranking = [names[name] for name in answer["ranking"]]
        why = _with_names(answer["why"], names)
        for item in answer["looks"]:
            item["strong"] = _with_names(item["strong"], names)
            item["weak"] = _with_names(item["weak"], names)
        delivery.says(f"Order: {', '.join(look.name for look in ranking)}. {why}")
    return {
        "looks": {
            look.key: {part: by_name[name][part] for part in ("scores", "strong", "weak", "faults")}
            for name, look in names.items()
        },
        "ranking": [look.key for look in ranking],
        "why": why,
    }


def _with_names(text: str, names: Mapping[str, Look]) -> str:
    """The owner knows the looks by their names. The judge writes “look-4”, or “Look 4”."""

    def name(found: re.Match[str]) -> str:
        look = names.get(f"look-{found[1]}")
        return f"“{look.name}”" if look else found[0]

    return re.sub(r"\blook[ -](\d+)\b", name, text, flags=re.IGNORECASE)


def _prompt(job: Job, concept: Concept, names: Mapping[str, Look], folder: Path) -> str:
    asks = [
        PROMPT.format(
            count=len(names),
            files=", ".join(f"{name}.png" for name in names),
            criteria="\n".join(f"  - {name}: {what}" for name, what in CRITERIA.items()),
        )
    ]
    if world := concept.universe:
        # Not its visual rules: they describe the current look, which would then win.
        about = describe(world.folder)
        asks += [f"THE SERIES: {world.name}\n{about['premise']}", "What every video needs:"]
        asks += [f"- {rule}" for rule in about["anchors"]]
        asks += ["What it never shows:", *(f"- {rule}" for rule in about["never"]), ""]
    if wish := job.input.get("wish"):
        asks.append(f"WHAT THE OWNER ASKED FOR, which counts for “fit”:\n{wish}\n")
    asks.append(for_prompt(job.lessons))
    return "\n".join(asks)


def _schema(names: Sequence[str]) -> dict[str, Any]:
    score = {"type": "integer", "enum": [1, 2, 3, 4, 5]}
    look = {
        "look": one_of(names),
        "scores": fields(dict.fromkeys(CRITERIA, score)),
        "strong": TEXT,
        "weak": TEXT,
        "faults": list_of(TEXT),
    }
    parts = {"looks": list_of(fields(look)), "ranking": list_of(one_of(names)), "why": TEXT}
    return fields(parts)


def _problem_of(answer: Mapping[str, Any], names: Sequence[str]) -> str:
    if sorted(item["look"] for item in answer["looks"]) != sorted(names):
        return "Judge each look once."
    return "" if sorted(answer["ranking"]) == sorted(names) else "Rank each look once."
