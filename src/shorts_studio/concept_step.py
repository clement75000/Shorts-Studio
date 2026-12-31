"""The step that creates a concept: Claude proposes a new series, and the owner approves it once.

Claude chooses the direction by itself, unless the owner typed a wish. It only answers with texts.
The code writes the files of the concept, decides its steps and checks it like every other concept.
After the approval, `install` copies it to `concepts/`, where later videos find it.
"""

import json
import re
import shutil
import tempfile
import unicodedata
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from shorts_studio import storytelling
from shorts_studio.concepts import GRAPHICS, PROMPTS, load_concept, universe_id
from shorts_studio.kit import load_kit
from shorts_studio.lessons import for_prompt
from shorts_studio.neutral import words_of_one_story
from shorts_studio.paths import KITS
from shorts_studio.schemas import TEXT, fields, list_of, one_of
from shorts_studio.settings import ConceptError, Settings
from shorts_studio.skill_log import at_work
from shorts_studio.steps import CONCEPT, CONCEPT_STEPS
from shorts_studio.store import NewConcept, NotAllowed
from shorts_studio.worker import Job

DRAFTS = 3
OTHERS = 2  # directions that Claude compared and did not choose
EXAMPLES = 3
QUESTIONS = (4, 7)  # the fewest and the most scoring questions
HIGHEST_WEIGHT = 3
SECONDS = (6, 60)  # the shortest and the longest video that Claude may choose
LONGEST_NAME = 40  # characters
LONGEST_THEME = 200
STYLE = "stylized"
KINDS = {"real": "real events", "invented": "invented stories"}

PROMPT = f"""
You are the creative director of a YouTube channel of short vertical videos. Create the concept of
a new series: what every video of it is about, and how it is told. An app then makes each video by
itself: story, script, voice, cartoon 3D pictures and captions.

- Compare three directions that are clearly different from each other, throw away the obvious one,
  and choose the best by yourself. Give the concept of that one, and a few words about the {OTHERS}
  others.
- A good series can give a hundred different videos, is understood in two seconds without knowing
  the others, and gives a reason to watch until the end and to come back.
- It is clearly different from the series that exist already, listed below.
- "kind" is "real" if the stories really happened, or if a video states anything about the real
  world, such as science, nature or records. The app then checks every fact against sources, and
  proven sources must exist for them. "invented" is only for pure fiction. Never choose "invented"
  for something that viewers could believe.
- "shortest" and "longest" are the length of a video in seconds, from {SECONDS[0]} to {SECONDS[1]}.
  Shorter is better if the stories allow it, because the 3D work is slow.
- There is always a narrator. "dialogue" says whether characters may speak too.
- "for_children" says whether children are the main audience. YouTube asks it, so be honest.
- Everything is built with code in Blender. No image or video model is used, and the pictures hold
  no text. Prefer few people, few places and movements that are simple to animate.
- Violence is never shown, nobody is mocked, and no existing character, brand or series is copied.
- A video has a voice and captions, with original music by natural instruments and a few simple
  sound effects under them. Many viewers watch without sound, so no story may depend on it.

THE SERIES BELONGS TO NO SINGLE TIME, COUNTRY OR STORY. Each video brings its own. So "name",
"summary", "look", "style_guide" and "advice" never name a year, a century, a country, a town, a
person or things of one period, not even as an example. If the owner asks for one, put it in
"first_theme", and make a series that can start there and go elsewhere.

What to write, in plain English:

- "name": at most {LONGEST_NAME} characters, easy to remember. "summary": one sentence.
- "why": two or three plain sentences that tell the owner why people would watch it.
- "look": one sentence about the pictures. They are always a cartoon in 3D.
- "style_guide": one page in Markdown for the artist and for the art director: picture, light and
  color, camera, people and things, from shot to shot, what to avoid. Rules that a reviewer can
  fail, not descriptions.
- "advice": what makes this series special in each kind of work, as short Markdown lists of 4 to 8
  points. The app already gives the general rules, the title and the length.
  - "idea": what a good story for this series is.
  - "fact_check": which claims matter most. Empty if the stories are invented.
  - "script": how the narrator tells it, the first line, the last line.
  - "shot_list": what the first picture shows, the rhythm, how the camera behaves.
  - "details": what the YouTube title and description promise.
- "scoring": {QUESTIONS[0]} to {QUESTIONS[1]} questions that mark a story idea from 0 (no) to 10
  (yes). "name" is one word in small letters, "weight" is 1 to {HIGHEST_WEIGHT}. One asks whether
  it is easy to build in 3D, and one whether it differs from the videos already made.
- "examples": {EXAMPLES} stories that this series could tell, each very different.
- "first_theme": the theme of the first video, in a few words, for the step that finds stories.
"""
BY_ITSELF = "The owner gave no wish. Choose the series by yourself."
WISH = """
WHAT THE OWNER WANTS THIS SERIES TO BE. It wins over your own preferences:
{wish}
"""
NOTE = """
The owner refused the last concept:
{last}

THE OWNER ASKED FOR THIS. Change what it needs, and keep the rest unless they want something else
entirely. It wins over the last concept:
{note}
"""

# The start of each prompt of the concept. Claude's advice comes after it. The $names are filled in
# for each video, and {series} once, here.
HEADS = {
    "idea": """\
Find story ideas for {series} Each video lasts $shortest to $longest seconds.

Theme chosen by the owner: $theme

Prefer variety: different stories, moods and endings within the theme.
""",
    "fact_check": """\
Check the facts for a video of {series}

Title: $title
Story: $story
Opening: $opening
It ends at: $end_point
Already known to be uncertain: $caution
""",
    "script": """\
Write the script of a video of {series}

Title: $title
Direction: $story
Opening: $opening
It ends at: $end_point

No greeting and no introduction, and do not give away the ending before the last line.
""",
    "shot_list": """\
Plan the pictures of a video of {series} The voice is already recorded; you choose what the viewer
sees while it speaks.

Title: $title
It ends at: $end_point
Look: $look

The video is tall, for phones. The captions are added later, so keep the subject near the middle.
""",
    "details": """\
Write the YouTube title and description of a Short of {series}

Working title: $title

No clickbait that the video does not answer, and do not give away the ending in the title.
""",
}
LINES = ("name", "summary", "why", "look", "first_theme")  # texts of one line


class BadConcept(Exception):
    """Claude did not manage to follow the rules. Another try usually works."""


def propose_concept(job: Job, concepts: Path, universes: Path) -> dict[str, Any]:
    with at_work(job, CONCEPT, None) as delivery:
        result = _propose(job, concepts, universes)
        delivery.says(f"“{result['name']}”: {result['summary']}")
    return result


def _propose(job: Job, concepts: Path, universes: Path) -> dict[str, Any]:
    base = _prompt(job, concepts)
    prompt, problems = base, []
    for draft in range(1, DRAFTS + 1):
        answer = job.modules.claude.ask(prompt, _schema())
        made = _tidy(answer)
        problems = _problems(made, concepts, universes)
        if not problems:
            folder = job.folder / f"draft-{draft}" / made["id"]
            _write(folder, made)
            try:
                load_concept(folder, universes)
            except ConceptError as error:
                problems = [str(error)]
            else:
                return made | {"folder": str(folder.resolve())}
        said = json.dumps(answer, ensure_ascii=False)
        listed = "\n".join(f"- {problem}" for problem in problems)
        prompt = f"{base}\nYour last draft:\n{said}\n"
        prompt += f"Correct these problems, and give everything again:\n{listed}"
    raise BadConcept(f"The concept still breaks a rule: {problems[0]}. Try again")


def adoption(output: Mapping[str, Any]) -> NewConcept:
    """What the video becomes when the owner approves this proposal."""
    theme = output["first_theme"]
    return NewConcept(output["id"], theme, theme, output["steps"])


def check_free(concept: str, concepts: Path, universes: Path) -> None:
    """Refuses the name of a concept or a universe that exists, also one with a mistake."""
    if (concepts / concept).exists() or (universes / universe_id(concept)).exists():
        raise NotAllowed(
            "A concept or a universe with this name was added in the meantime. Ask Claude for"
            " another name"
        )


def install(output: Mapping[str, Any], concepts: Path) -> Path:
    """Copies an approved concept to its place. One that is already there is never replaced."""
    target = concepts / output["id"]
    if target.exists():  # the app stopped just after the copy
        return target
    concepts.mkdir(parents=True, exist_ok=True)
    # Somewhere else first, so that a cut copy is never used.
    waiting = Path(tempfile.mkdtemp(prefix=".new-", dir=concepts))
    try:
        shutil.copytree(output["folder"], waiting / target.name)
        (waiting / target.name).replace(target)
    finally:
        shutil.rmtree(waiting, ignore_errors=True)
    return target


# --- Claude's answer ---------------------------------------------------------------------------


def _schema() -> dict[str, Any]:
    whole, yes_or_no = {"type": "integer"}, {"type": "boolean"}
    question = fields({"name": TEXT, "question": TEXT, "weight": whole})
    return fields(
        {name: TEXT for name in LINES}
        | {"kind": one_of(KINDS), "shortest": whole, "longest": whole}
        | {"dialogue": yes_or_no, "for_children": yes_or_no, "style_guide": TEXT}
        | {"advice": fields({step: TEXT for step in HEADS}), "scoring": list_of(question)}
        | {"examples": list_of(fields({"title": TEXT, "story": TEXT}))}
        | {"others": list_of(fields({"name": TEXT, "idea": TEXT, "why_not": TEXT}))}
    )


def _tidy(answer: Mapping[str, Any]) -> dict[str, Any]:
    """The answer as it is saved and shown, with what the code decides by itself."""
    made = {name: _line(answer[name]) for name in LINES}
    made |= {name: answer[name] for name in ("shortest", "longest", "dialogue", "for_children")}
    real = answer["kind"] == "real"
    # A series about the real world always checks its facts, whatever Claude thinks of it.
    steps = [step for step in CONCEPT_STEPS if real or step != "fact_check"]
    return made | {
        "id": _id(made["name"]),
        "real_events": real,
        "steps": steps,
        "style_guide": _text(answer["style_guide"]),
        "advice": {step: _text(answer["advice"][step]) for step in HEADS if step in steps},
        "scoring": [part | {"question": _line(part["question"])} for part in answer["scoring"]],
        "examples": answer["examples"],
        "others": answer["others"],
    }


def _line(text: str) -> str:
    return " ".join(_text(text).split())


def _text(text: str) -> str:
    """Without control characters, which a settings file cannot hold."""
    kept = (letter for letter in text if letter in "\n\t" or unicodedata.category(letter)[0] != "C")
    return "".join(kept).strip()


def _id(name: str) -> str:
    """The name of the folder: "Tiny Stories" becomes tiny_stories."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", plain).strip("_")


def _problems(made: Mapping[str, Any], concepts: Path, universes: Path) -> list[str]:
    """What the reader of concepts cannot see by itself, in words that Claude can act on."""
    found = [f"{name} is empty" for name in LINES if not made[name]]
    found += [f"advice for {step} is empty" for step, text in made["advice"].items() if not text]
    if not made["style_guide"]:
        found.append("style_guide is empty")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", made["id"]) or len(made["name"]) > LONGEST_NAME:
        found.append(f"name must start with a letter and have at most {LONGEST_NAME} characters")
    else:
        try:
            check_free(made["id"], concepts, universes)
        except NotAllowed:
            found.append(f"the name {made['name']} is already used, so choose another one")
    if len(made["first_theme"]) > LONGEST_THEME:
        found.append(f"first_theme must have at most {LONGEST_THEME} characters")
    if not SECONDS[0] <= made["shortest"] <= made["longest"] <= SECONDS[1]:
        found.append(f"shortest and longest must be in order, from {SECONDS[0]} to {SECONDS[1]}")
    found += _scoring_problems(made["scoring"])
    if len(made["examples"]) != EXAMPLES:
        found.append(f"give exactly {EXAMPLES} examples")
    shared = {name: made[name] for name in ("name", "summary", "look", "style_guide")}
    shared |= {f"advice for {step}": text for step, text in made["advice"].items()}
    for name, text in shared.items():
        if words := sorted(set(words_of_one_story(text))):
            found.append(f"{name} names one time, place or story, so remove: {', '.join(words)}")
    return found


def _scoring_problems(scoring: list[dict[str, Any]]) -> list[str]:
    found = []
    names = [part["name"] for part in scoring]
    if not QUESTIONS[0] <= len(names) <= QUESTIONS[1]:
        found.append(f"scoring needs {QUESTIONS[0]} to {QUESTIONS[1]} questions")
    if len(set(names)) != len(names) or not all(re.fullmatch("[a-z][a-z0-9_]*", n) for n in names):
        found.append("each scoring name is a different word in small letters")
    if not all(part["question"] and 1 <= part["weight"] <= HIGHEST_WEIGHT for part in scoring):
        found.append(f"each scoring part needs a question and a weight of 1 to {HIGHEST_WEIGHT}")
    return found


# --- The files ---------------------------------------------------------------------------------


def _write(folder: Path, made: Mapping[str, Any]) -> None:
    series = f'"{made["name"]}", a series of short vertical videos: {made["summary"].rstrip(".")}.'
    files = {
        "concept.toml": _settings(made),
        "scoring.toml": _scoring(made["scoring"]),
        f"art_direction/{STYLE}.md": made["style_guide"],
    }
    for step, advice in made["advice"].items():
        # A dollar sign of Claude's is only a dollar sign, never a $name.
        head = HEADS[step].replace("{series}", series.replace("$", "$$"))
        files[f"prompts/{step}.md"] = f"{head}\nFor this series:\n\n{advice.replace('$', '$$')}"
    for name, text in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{text.rstrip()}\n", encoding="utf-8")


def _settings(made: Mapping[str, Any]) -> str:
    steps = "".join(f"  {_toml(step)},\n" for step in made["steps"])
    graphics = ""
    if {"fact_check", "texts"} <= set(made["steps"]):
        graphics = f"graphics = {json.dumps(GRAPHICS)} # Claude may show some, from checked facts\n"
    return f"""\
# {made["name"]}: proposed by Claude, approved by the owner.

name = {_toml(made["name"])}
summary = {_toml(made["summary"])}
look = {_toml(made["look"])}
style = {_toml(STYLE)}
dialogue = {_toml(made["dialogue"])}
for_children = {_toml(made["for_children"])}
claude_builds = true # Claude improves the scenes with its own Blender code, without restriction
{graphics}
steps = [
{steps}]

[length] # seconds
shortest = {made["shortest"]}
longest = {made["longest"]}

[format] # pixels
width = 1080
height = 1920
"""


def _scoring(scoring: Iterable[Mapping[str, Any]]) -> str:
    parts = [
        "# How story ideas are scored. Claude marks each question from 0 (no) to 10 (yes).\n"
        "# A weight of 2 counts twice as much as a weight of 1.\n"
    ]
    for part in scoring:
        question = _toml(part["question"])
        parts.append(f"[{part['name']}]\nquestion = {question}\nweight = {part['weight']}\n")
    return "\n".join(parts)


def _toml(value: str | bool) -> str:
    """TOML writes texts, true and false as JSON does, once control characters are gone."""
    return json.dumps(value, ensure_ascii=False)


# --- The question to Claude --------------------------------------------------------------------


def _prompt(job: Job, concepts: Path) -> str:
    kit = load_kit(KITS / "neutral" / "kit.toml", KITS / "neutral")
    parts = [
        PROMPT,
        "THE SERIES THAT EXIST ALREADY",
        "\n".join(_existing(concepts)) or "None yet",
        "\nWHAT THE 3D PARTS CAN SHOW TODAY. More can be built with code for each video.",
        *(f"- Place: {place.description}" for place in kit.places.values()),
        *(f"- Model: {model.description}" for model in kit.models.values()),
        *(f"- Light: {light}" for light in kit.lights.values()),
        "",
        storytelling.for_concept(),
        for_prompt(job.lessons),
        WISH.format(wish=job.project.theme) if job.project.theme else BY_ITSELF,
    ]
    if job.feedback:
        last = json.dumps(job.history[-1], ensure_ascii=False) if job.history else "It is lost."
        parts.append(NOTE.format(last=last, note=job.feedback))
    return "\n".join(parts)


def _existing(concepts: Path) -> list[str]:
    """Also those with a mistake somewhere, as far as they can be read."""
    found = []
    for path in sorted(concepts.glob("[!._]*/concept.toml")):
        try:
            values = Settings(path).values
        except ConceptError:
            continue
        found.append(f"- {values.get('name', path.parent.name)}: {values.get('summary', '')}")
    return found


# Every prompt that a concept can have needs a start, or a new concept would not load.
if HEADS.keys() != PROMPTS.keys():
    raise RuntimeError("concept_step.HEADS and concepts.PROMPTS must have the same steps")
