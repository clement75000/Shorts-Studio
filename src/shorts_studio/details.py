"""The publishing details: title, description and YouTube's questions, and the final approval.

Claude writes the title and a few sentences, and links each one to the checked facts, like the
lines of a script. The app adds what every description must have: the sources, the sentence about
the synthetic voice, and the authors of the 3D models. Claude cannot leave these out.
"""

import json
import re
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from shorts_studio import dialogue, storytelling
from shorts_studio.concepts import Concept
from shorts_studio.lessons import for_prompt
from shorts_studio.schemas import TEXT, fields, list_of
from shorts_studio.script import line_problems, show_facts
from shorts_studio.skill_log import at_work
from shorts_studio.worker import Job

TEXTS = Path(__file__).parent / "texts"
DRAFTS = 3
LONGEST_TITLE = 100  # YouTube's limits, in characters
LONGEST_DESCRIPTION = 5000
SHOWN_TITLE = 60  # a phone cuts longer ones
MOST_SENTENCES = 5
HASHTAGS = (2, 5)
MOST_SOURCES = 8

FACTS_ONLY = """\
- Use only the numbered facts below. The working title and the script are only a direction: leave
  out anything that is not in the facts.
- The title and every sentence give the numbers of all the facts they rely on. If one states
  nothing about the real world that could be false, give no number and explain in
  "not_a_fact_because" why nothing in it could be false.
- A fact with a "must say" text: exactly those words must be in the description.
- Never invent quotes. Use quotation marks only for words copied exactly from a passage."""
INVENTED = """\
- The story is invented, and there are no facts. "facts" is always empty. In "not_a_fact_because",
  say in a few words why the text states nothing about the real world.
- Never present the story as true. Use no real person or brand, and no quotation marks."""
RULES = f"""
Rules:

{{truth}}
- The title has at most {SHOWN_TITLE} characters.
- The description has 1 to {MOST_SENTENCES} sentences.
- No wounds, blood or description of killing.
- {HASHTAGS[0]} to {HASHTAGS[1]} hashtags, without the # sign: single words of letters and
  digits that people really search for.
- Do not write about sources, the voice, the animation or credits. The app adds these.
"""

REVIEW = """
You check the title and description of a video before it is published. Be suspicious: the viewers
will believe every word. Compare each text with the facts whose numbers it gives, and with their
passages. Report a text if it says something that they do not prove, if it sounds more certain than
they are, if it is marked as "not a fact" but could be false, if it promises something that the
script does not show, or if it describes violence openly. Do not report style. Report nothing if
everything is right.
"""

STORY_REVIEW = """
You check the title and description of a short invented story before it is published. The characters
and what they do are invented, and that is fine. Report a text only if a viewer would take it for a
true statement about the real world, if it names a real person, a brand or a character of someone
else's work, if it promises something that the script does not show, or if it describes violence.
Do not report style. Report nothing if everything is right.
"""

ALTERED = {
    True: "The scene is a realistic picture of real people and events, made by a computer."
    " YouTube asks for the label on realistic scenes that were not filmed, and does not say that"
    " 3D animation is an exception, so yes is the safe answer.",
    False: "The pictures are clearly unrealistic animation, which YouTube does not ask to label.",
}
FOR_CHILDREN = {
    True: "The settings of this concept say that it is made for children.",
    False: "The video is made for a general audience, and nothing in it is aimed at children.",
}


class BadDetails(Exception):
    """The details cannot be used. The message says why."""


def write_details(job: Job, concept: Concept) -> Any:
    with at_work(job, "details", concept) as delivery:
        details = _write(job, concept)
        delivery.says(f"“{details['title']}”, with its description")
    return details


def _write(job: Job, concept: Concept) -> dict[str, Any]:
    script = job.results.get("script") or {"lines": [], "facts": {}, "source_note": ""}
    facts = {int(number): fact for number, fact in script["facts"].items()}
    base = _prompt(job, concept, script, facts)
    prompt, problems = base, []
    for draft in range(1, DRAFTS + 1):
        title, sentences, hashtags = _read(job.modules.claude.ask(prompt, _schema()))
        problems = find_problems(title, sentences, hashtags, facts, script["source_note"])
        if not problems:
            flags = _review(job, concept, script, [title, *sentences], facts)
            if not flags or draft == DRAFTS:
                return _result(job, concept, title, sentences, hashtags, facts, flags)
            problems = list(flags.values())
        shown = _show([title, *sentences])
        listed = "\n".join(f"- {problem}" for problem in problems)
        prompt = f"{base}\nYour last draft:\n{shown}\nCorrect these problems:\n{listed}"
    raise BadDetails(f"The title or description still breaks a rule. {problems[0]} Try again")


def ask_final_approval(job: Job, concept: Concept) -> Any:
    """Puts the video and its details together, after a last check of what is required."""
    details, video = job.results["details"], Path(job.results["edit"]["video"])
    if not video.is_file():
        raise BadDetails("The finished video is missing. Run the Edit step again")
    missing = missing_notices(details["description"], _notices(job, concept))
    if missing:
        raise BadDetails(
            f'The description must say: "{missing[0]}". Run the Publishing details step again'
        )
    return {"video": str(video), "details": details, "credits": _credits(job, concept)}


def missing_notices(description: str, notices: Sequence[str]) -> list[str]:
    return [notice for notice in notices if notice not in description]


# --- Claude's part ----------------------------------------------------------------------------


def _prompt(job: Job, concept: Concept, script: Mapping[str, Any], facts) -> str:
    story = job.results["idea"]["ideas"][job.choices["idea"]]
    rules = RULES.format(truth=FACTS_ONLY if concept.real_events else INVENTED)
    guide = storytelling.for_details(concept.real_events)
    parts = [concept.prompt("details", title=story["title"]), rules, guide]
    if facts:
        parts += ["FACTS", show_facts(facts)]
    spoken = dialogue.spoken_text(script)
    parts.append(f"THE SCRIPT\n{spoken}\n" if spoken else f"THE VIDEO\n{story['story']}\n")
    if script["source_note"]:
        parts.append(f"On the screen during the whole video: {script['source_note']}\n")
    parts.append(for_prompt(job.lessons))
    if job.feedback:
        if job.history:
            last = job.history[-1]
            parts.append(f"The owner refused this:\n{last['title']}\n{last['description']}\n")
        parts.append(f"The owner asked for:\n{job.feedback}\n")
    return "\n".join(parts)


def _schema() -> dict[str, Any]:
    text = fields({"text": TEXT, "facts": list_of({"type": "integer"}), "not_a_fact_because": TEXT})
    return fields({"title": text, "description": list_of(text), "hashtags": list_of(TEXT)})


def _read(answer: Any) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
    def read(item: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "text": " ".join(item["text"].split()),
            "facts": sorted({number for number in item["facts"] if type(number) is int}),
            "not_a_fact_because": item["not_a_fact_because"].strip(),
        }

    try:
        hashtags = [tag.strip().lstrip("#") for tag in answer["hashtags"]]
        return read(answer["title"]), [read(item) for item in answer["description"]], hashtags
    except (KeyError, TypeError, AttributeError) as error:
        raise BadDetails("Claude's answer is incomplete. Try again") from error


def find_problems(
    title: Mapping[str, Any],
    sentences: Sequence[Mapping[str, Any]],
    hashtags: Sequence[str],
    facts: Mapping[int, Mapping[str, Any]],
    source_note: str = "",
) -> list[str]:
    problems = []
    if len(title["text"]) > SHOWN_TITLE:
        problems.append(f"The title has {len(title['text'])} characters; at most {SHOWN_TITLE}.")
    if not 1 <= len(sentences) <= MOST_SENTENCES:
        problems.append(f"The description must have 1 to {MOST_SENTENCES} sentences.")
    if not HASHTAGS[0] <= len(set(hashtags)) == len(hashtags) <= HASHTAGS[1]:
        problems.append(f"Write {HASHTAGS[0]} to {HASHTAGS[1]} different hashtags.")
    problems += [
        f'The hashtag "{tag}" must be one word of letters and digits.'
        for tag in hashtags
        if not tag.isalnum()
    ]
    # Words that a fact requires may be anywhere in the description, or on the screen.
    everywhere = "\n".join([source_note, *(item["text"] for item in sentences)])
    named = [("The title", title)]
    named += [(f"Sentence {number}", item) for number, item in enumerate(sentences, 1)]
    for name, item in named:
        if re.search(r"[<>]", item["text"]):
            problems.append(f"{name} has a < or > sign, which YouTube refuses.")
        line = {**item, "spoken": item["text"], "on_screen": ""}
        problems += [f"{name} {problem}" for problem in line_problems(line, facts, everywhere)]
    return problems


def _review(job: Job, concept: Concept, script, items, facts) -> dict[int, str]:
    """What a second look finds, by position: 0 is the title."""
    spoken = dialogue.spoken_text(script)
    parts = [REVIEW if concept.real_events else STORY_REVIEW]
    if facts:
        parts += ["FACTS", show_facts(facts)]
    prompt = "\n".join([*parts, "THE SCRIPT", spoken, "TEXTS", _show(items)])
    problem = fields({"text": {"type": "integer"}, "problem": TEXT})
    answer = job.modules.claude.ask(prompt, fields({"problems": list_of(problem)}))
    try:
        found = {item["text"]: str(item["problem"]).strip() for item in answer["problems"]}
    except (KeyError, TypeError) as error:
        raise BadDetails("The description could not be reviewed. Try again") from error
    return {n: f"Text {n}: {text}" for n, text in found.items() if 0 <= n < len(items) and text}


def _show(items: Sequence[Mapping[str, Any]]) -> str:
    shown = []
    for number, item in enumerate(items):
        proof = f"facts {item['facts']}" if item["facts"] else "not a fact"
        kind = "title" if number == 0 else "description"
        shown.append(f"{number}. {kind}: {json.dumps(item['text'])}, {proof}")
    return "\n".join(shown) + "\n"


# --- The app's part ---------------------------------------------------------------------------


def _notices(job: Job, concept: Concept) -> list[str]:
    """The sentences that the description of this video must have."""
    texts = _texts(job.project.language)
    notices = []
    if "voice" in job.results:
        speak = dialogue.speakers(job.results["script"])
        notices.append(texts["voices"] if speak else texts["voice"])
    if concept.lifelike:
        notices.append(texts["pictures"])
    return notices + _credits(job, concept)


def _credits(job: Job, concept: Concept) -> list[str]:
    """The authors of the 3D models that this video shows, as their licences ask."""
    shown = {member["model"] for member in job.results["shot_list"]["cast"]}
    credits = [
        model.credits[concept.style]
        for name, model in concept.kit.models.items()
        if name in shown and concept.style in model.credits
    ]
    return list(dict.fromkeys(credits))


def _texts(language: str) -> dict[str, str]:
    path = TEXTS / f"{language}.toml"
    if not path.is_file():
        raise BadDetails(f"The app has no sentences for videos in this language: {language}")
    return tomllib.loads(path.read_text(encoding="utf-8"))


def _result(job: Job, concept: Concept, title, sentences, hashtags, facts, flags) -> Any:
    texts = _texts(job.project.language)
    used = sorted({number for item in [title, *sentences] for number in item["facts"]})
    # The sources of the whole video, those of the description first.
    order = [*used, *(number for number in facts if number not in used)]
    sources = {
        source["url"]: f"{source['title']}, {source['publisher']}: {source['url']}"
        for number in order
        for source in facts[number]["sources"]
        if source["verdict"] == "supports"
    }
    parts = [" ".join(item["text"] for item in sentences)]
    if sources:
        parts.append("\n".join([texts["sources"], *list(sources.values())[:MOST_SOURCES]]))
    notices = _notices(job, concept)
    ours = (texts["voice"], texts["voices"], texts["pictures"])
    credits = [notice for notice in notices if notice not in ours]
    parts.append(" ".join(notice for notice in notices if notice not in credits))
    if credits:
        parts.append("\n".join([texts["credits"], *credits]))
    parts.append(" ".join(f"#{tag}" for tag in hashtags))
    # YouTube refuses these two signs, and the title of a web page may have them.
    description = re.sub(r"[<>]", "", "\n\n".join(part for part in parts if part))
    if len(title["text"]) > LONGEST_TITLE or len(description) > LONGEST_DESCRIPTION:
        raise BadDetails("The title or the description is too long for YouTube. Try again")
    folder = job.folder / "text"
    folder.mkdir()
    saved = {"title": title["text"], "description": description}
    (folder / f"{job.project.language}.json").write_text(
        json.dumps(saved, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    altered = concept.lifelike
    music = job.results.get("soundtrack", {}).get("music")
    return saved | {
        "ai_music": isinstance(music, dict) and music["by"] == "ace-step",
        "altered": {"answer": altered, "reason": ALTERED[altered]},
        "for_children": {
            "answer": concept.for_children,
            "reason": FOR_CHILDREN[concept.for_children],
        },
        "texts": [
            {**item, "warning": flags.get(number, "")}
            for number, item in enumerate([title, *sentences])
        ],
        "facts": {str(number): facts[number] for number in used},
    }
