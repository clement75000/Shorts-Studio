"""The texts of a series: its approved design, kept with its settings, and used again.

A design is code, and its settings are data beside it: colors, fonts, sizes, places and times. The
next video uses the same code if it passes the checks with the new texts, so Claude writes code
only when something must change. A video may also try one other setting. The app notes which video
tried what, so that the results of the videos can be compared once it reads them.
"""

import json
import logging
import re
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from shorts_studio import motion
from shorts_studio.concepts import Concept
from shorts_studio.lessons import for_prompt
from shorts_studio.modules import BadDesign, Paused, PlanLimit
from shorts_studio.schemas import TEXT, fields, one_of
from shorts_studio.skill_log import at_work
from shorts_studio.video import text_data
from shorts_studio.worker import Job

log = logging.getLogger(__name__)

DESIGN = "Design.tsx"
NOTES = "videos.jsonl"  # what each approved video looked like
NOT_READY = "only-an-example.txt"  # this design does not suit every video, so Claude adapts it
NONE = "none"

type Look = dict[str, str | float]

PROMPT = """
You are the motion designer of a series of short vertical videos. The texts on the screen have a
look that viewers know, kept as settings. This video may try ONE other setting, so that the owner
learns later, from the results of the videos, what keeps people watching.

- Choose the change that is most likely to help viewers read the captions or stay longer, with a
  reason that you can explain. Change it enough to matter, not so much that the series looks like
  another one.
- "name" is a setting of the list, and "value" its new value, written in the same way. Answer
  with the name "{none}" if no change is worth a try.
- Do not try again what an earlier video tried.
- "why" is one plain sentence for the owner of the app.
"""


# --- The settings of a design -------------------------------------------------------------------


def settings_of(design: Path) -> Path:
    """`remotion_engine.py` and `render.mjs` look for them there too."""
    return design.with_suffix(".json")


def write(design: Path, code: str, look: Mapping[str, Any]) -> None:
    design.parent.mkdir(parents=True, exist_ok=True)
    design.write_text(code, encoding="utf-8")
    settings_of(design).write_text(json.dumps(look, indent=2), encoding="utf-8")


def read_look(design: Path) -> Look:
    """Empty for a design made before there were settings."""
    try:
        return json.loads(settings_of(design).read_text(encoding="utf-8"))
    except OSError, ValueError:
        return {}


def value_of(text: str) -> str | float:
    """A number if it is one, because the code computes with it."""
    text = text.strip()
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    return float(text) if re.fullmatch(r"-?\d*\.\d+", text) else text


def find_problems(code: str, look: Mapping[str, Any]) -> list[str]:
    used = set(re.findall(r"\blook\.(\w+)", code))
    found = [f'The code reads look.{name}, but "look" has no {name}' for name in used - set(look)]
    found += [f'The code never reads look.{name}, a setting of "look"' for name in set(look) - used]
    for name, value in look.items():
        if not re.fullmatch(r"[a-z]\w{0,39}", name):
            found.append(f'"{name}" is not a simple name for a setting')
        if isinstance(value, str) and not re.fullmatch(r"(?!.*url)[\w#.,()%\s/-]{1,100}", value):
            found.append(f"look.{name} is not a color, a word or a number")
    return sorted(found)


# --- The design that a series keeps -------------------------------------------------------------


def design_of(data: Path, concept: str) -> Path:
    return data / "designs" / concept / DESIGN


def is_ready(data: Path, concept: str) -> bool:
    """Whether the design suits other videos too, and not only the one it was made for."""
    kept = design_of(data, concept)
    return kept.is_file() and bool(read_look(kept)) and not kept.with_name(NOT_READY).exists()


def keep(data: Path, concept: str, video: int, output: Mapping[str, Any]) -> None:
    """The owner approved a video, so later videos of its concept should look like it.

    A setting that it only tried goes back: one video proves nothing.
    """
    if not output.get("design") or not Path(output["design"]).is_file():
        return  # the app's own texts
    design, kept = Path(output["design"]), design_of(data, concept)
    look, trial = read_look(design), output.get("trial")
    if trial and look.get(trial["name"]) != trial["after"]:
        trial = None  # a correction changed it since
    kept.parent.mkdir(parents=True, exist_ok=True)
    line = {"video": video, "trial": trial, "look": dict(look)}
    with (kept.parent / NOTES).open("a", encoding="utf-8") as file:
        file.write(f"{json.dumps(line)}\n")
    if trial:
        look[trial["name"]] = trial["before"]
    shutil.copyfile(design, kept)
    settings_of(kept).write_text(json.dumps(look, indent=2), encoding="utf-8")
    if output.get("reusable"):
        kept.with_name(NOT_READY).unlink(missing_ok=True)
    else:
        kept.with_name(NOT_READY).write_text("Claude adapts it to each video.", encoding="utf-8")


def videos(data: Path, concept: str) -> list[dict[str, Any]]:
    """The approved videos in their order, each with what it tried."""
    try:
        lines = (design_of(data, concept).parent / NOTES).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    found: dict[int, dict[str, Any]] = {}
    for line in lines:
        try:
            noted = json.loads(line)
            found.pop(noted["video"], None)  # approved twice: the last one counts
            found[noted["video"]] = noted
        except ValueError, KeyError, TypeError:
            continue  # cut off by a power failure
    return list(found.values())


# --- Another video, to test a design ------------------------------------------------------------


def other_video(concept: Concept) -> dict[str, Any]:
    """Texts that are harder than most: long words, two speakers, no note, and a graphic."""
    said = {
        "line-1": ("narrator", "Extraordinarily complicated responsibilities"),
        "line-2": ("first", "Misunderstandings? Unquestionably!"),
        "line-3": ("second", "No. I am here, and you are not"),
        "line-4": ("narrator", "Everybody underestimated the consequences"),
    }
    lines, words, at = [], [], 0.2
    for name, (speaker, text) in said.items():
        start = at
        for word in text.split():
            words.append({"text": word, "start": at, "end": at + 0.3, "line": name})
            at += 0.3
        lines.append({"id": name, "speaker": speaker, "text": text, "start": start, "end": at})
        at += 0.3
    extra = {"line-1": "A place with quite a long name, long ago"}
    texts = text_data(words, lines, round(at + 0.5, 1), "", extra, concept.countdown)
    if concept.graphics:
        items = [
            {"name": "the first thing", "figure": "120 metres", "part": 1.0},
            {"name": "the second one", "figure": "1,500 cm", "part": 0.125},
        ]
        first = round(lines[2]["start"] * texts["fps"])
        shown = " ".join(f"{item['name']} {item['figure']}" for item in items)
        graphic = {"id": "graphic-1", "kind": "size", "from": first, "to": first + 48}
        texts["graphics"] = [graphic | {"text": shown, "items": items}]
    texts["shots"] = [{"from": 0, "to": texts["frames"]}]
    return texts


# --- One other setting, to learn from -----------------------------------------------------------


def wants_trial(data: Path, concept: str) -> bool:
    """Every other video, so that there is always one like the series to compare with."""
    known = videos(data, concept)
    return bool(known) and not known[-1]["trial"]


def choose_trial(job: Job, concept: Concept, look: Look, data: Path) -> dict[str, Any] | None:
    """One setting that this video tries. A problem never stops the step."""
    earlier = [video["trial"] for video in videos(data, concept.id) if video["trial"]]
    parts = [
        PROMPT.format(none=NONE),
        motion.for_artist(),
        concept.style_guide,
        for_prompt(job.lessons),
        "THE SETTINGS",
        json.dumps(look, indent=2),
        "WHAT EARLIER VIDEOS TRIED",
        *(f"- {one['name']}: {one['before']} became {one['after']}" for one in earlier),
    ]
    schema = fields({"name": one_of([NONE, *look]), "value": TEXT, "why": TEXT})
    try:
        with at_work(job, "trial", concept) as delivery:
            answer = job.modules.claude.ask("\n".join(parts), schema)
            name, after = answer["name"], value_of(answer["value"])
            if name == NONE:
                delivery.says("No other setting is worth a try in this video.")
                return None
            trial = {"name": name, "before": look[name], "after": after}
            trial["why"] = " ".join(answer["why"].split())
            is_same_kind = isinstance(after, str) == isinstance(look[name], str)
            if after == look[name] or not is_same_kind:
                raise BadDesign(f"{after} cannot replace {look[name]}")
            delivery.says(f"{name}: {trial['before']} becomes {after}. {trial['why']}")
        return trial
    except Paused, PlanLimit:
        raise
    except Exception as error:
        log.warning("No other setting is tried: %s", error)
        return None
