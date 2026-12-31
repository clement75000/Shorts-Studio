"""Writes the script from checked facts only.

Claude writes, the code checks the rules, and a second question to Claude looks for facts that
have no proof. Mistakes go back to Claude; what is left is shown to the owner, who decides.

When every fact is proven, a script editor, also Claude, reads the story once and may ask for
changes. The new version must pass the same checks, or the version before it is kept.
"""

import json
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from shorts_studio import storytelling, universe
from shorts_studio.concepts import Concept
from shorts_studio.dialogue import (
    MOST_CHARACTERS,
    NARRATOR,
    character_problems,
    speaker,
)
from shorts_studio.facts import USABLE, words
from shorts_studio.lessons import for_prompt, request
from shorts_studio.schemas import TEXT, fields, list_of
from shorts_studio.skill_log import at_work
from shorts_studio.worker import Job

log = logging.getLogger(__name__)

DRAFTS = 3
DRAFTS_AFTER_EDITOR = 2
MOST_NOTES = 3
MOST_LINES = 12
WORDS_PER_SECOND = 2.5  # calm narration; the real length comes from the voice
SLOWEST = 2.0
NOTE_WORDS = 10
MOST_EXTRA_TEXTS = 3

RULES = f"""
Rules:

- Use only the numbered facts below. The direction above is only a direction: it may contain
  things that turned out to be unproven, so leave out anything that is not in the facts.
- Every line gives the numbers of all the facts it relies on. A line may be an atmosphere, a
  question or a transition only if it states nothing about the real world that could be false: no
  name, date, place, number, action, weather or feeling of a real person. Then give no fact
  number, and explain in "not_a_fact_because" why nothing in it could be false.
- "source_note" is a small text that stays on the screen during the whole video, such as
  "According to Suetonius". It names the source once, so that the voice never has to. At most
  {NOTE_WORDS} words; empty if no fact needs it.
- Tell one version of the story from beginning to end. If several authors tell it differently,
  choose the one with the best story, name them in the note, and leave the others out.
- The narration never talks about sources: no "Suetonius writes", "according to", "in another
  account" or "the story says".
- A fact with a "must say" text: exactly those words must be in the note, or in the line's text
  on screen if only that line needs them. If you cannot do both, leave the fact out.
- Never invent quotes. Use quotation marks only for words copied exactly from a passage.
- Suggest danger, never show it: no wounds, blood, bodies or description of killing.
- "spoken" is the narration, which also appears as captions. "on_screen" is an extra text of at
  most 8 words, and is almost always empty. Use it only for what the voice does not say, such as
  a date or a place, in at most {MOST_EXTRA_TEXTS} lines.
"""

# For a concept without a fact check: its stories are invented.
STORY_RULES = f"""
Rules:

- The story is invented, and there are no facts. "facts" is empty in every line. In
  "not_a_fact_because", say in a few words why the line states nothing about the real world.
- Never state anything about the real world as true, and use no real person, brand or event.
- "source_note" is empty.
- Never show or describe violence, wounds or anything that would frighten a child.
- "spoken" is the narration, which also appears as captions. "on_screen" is an extra text of at
  most 8 words, and is almost always empty. Use it in at most {MOST_EXTRA_TEXTS} lines.
{{telling}}"""
NARRATOR_TELLS = "- Do not use quotation marks. The narrator tells what someone says.\n"

DIALOGUE = f"""
WHO SPEAKS

- "speaker" of a line is "{NARRATOR}", or the id of a character who says it aloud in the picture.
  A line has one speaker, and holds only the words that are heard: no "he says", no name before
  the words, no quotation marks around them and no stage direction.
- "characters" lists only those who speak, at most {MOST_CHARACTERS}, and is empty if nobody does.
  "id" is a short name in small letters, such as "engineer". "who" gives the age, the gender, the
  temperament and the part in the story, so that a voice can be chosen. It is never in the video.
  A character of the universe keeps the id that it has there, so that its voice stays the same.
- Let someone speak only if it makes the story stronger than the narrator would: a wish, an order,
  a wrong idea, an answer. Few words, as people really talk. The narrator never repeats them.
"""
DIALOGUE_FACTS = """\
- These are real people. A character only says words that a passage below quotes as really spoken
  by this person, copied exactly, and at the moment when they were said. The line gives the number
  of that fact. Never invent, shorten in the middle, translate or improve what they said. If no
  fact has such words, nobody speaks: that is normal, and the narrator tells the story.
"""
REVIEW_DIALOGUE = """
Some lines are said aloud by a character. For a real person, report such a line if its passage does
not show that this very person spoke these words, or if they were said at another moment than the
line suggests.
"""

REVIEW = """
You check the script of a history video before it is made. Be suspicious: the viewers will believe
every word.

For each line, compare the words with the facts whose numbers it gives, and with their passages.
The source note is on the screen during the whole video, so
it already tells viewers who the story comes from: do not ask for the name again in a line.
Report a line if:

- it says something about the real world that its facts and passages do not prove, even a small
  detail such as a sound, a time of day, a colour, a movement or a feeling;
- it makes something sound more certain than the facts do;
- it is marked as "not a fact" but states something that could be false;
- it describes violence openly;
- it mixes in the version of an author whom the note does not name.

Do not report style. Report nothing if everything is proven.
"""

STORY_REVIEW = """
You check the script of a short invented story before it is made. The characters and what they do
are invented, and that is fine. Report a line only if:

- a viewer would take it for a true statement about the real world, such as science, health,
  history or an animal's real behavior;
- it names or clearly means a real person, a brand, or a character of someone else's work;
- it describes violence, or would frighten a child.

Do not report style. Report nothing if everything is right.
"""

EDITOR = f"""
You are the script editor of a series of short videos. Another writer wrote the script below, and
it already passed its checks. Judge only the story, as someone who scrolls past on a phone.

- Give at most {MOST_NOTES} notes, the most important first, and only for a problem that a viewer
  would feel. If the script works, give none. Do not look for faults to seem useful.
- Each note names the line, or 0 for the whole script, says what the viewer feels there, and gives
  one change that the writer can make.
{{truth}}
- The brief, the source note and the number of words are fixed.
"""


EDITOR_FACTS = """\
- The writer can only use the facts below. Never ask for something that they do not say, and never
  ask to make something sound more certain. A question or an atmosphere may rest on no fact."""
EDITOR_INVENTED = """\
- The story is invented, so there are no facts. Never ask for a statement about the real world."""


@dataclass(frozen=True)
class Draft:
    note: str
    lines: list[dict[str, Any]]
    characters: list[dict[str, str]]  # those who speak; the narrator is not one of them


class BadScript(Exception):
    """Claude did not manage to follow the rules. Another try usually works."""


def write_script(job: Job, concept: Concept) -> Any:
    story = job.results["idea"]["ideas"][job.choices["idea"]]
    facts = {}
    if concept.real_events:
        facts = usable_facts(job.results["fact_check"], job.confirmed_by_owner)
    limits = word_limits(concept)
    base = _writing_prompt(job, concept, story, facts, limits)
    with at_work(job, "script", concept) as delivery:
        script, flags = _proven_draft(job, concept, base, facts, limits, DRAFTS)
        delivery.says(_summary(script))
    if not flags and (wishes := _edit(job, concept, story, script, facts)):
        again = [base, "Your last draft:", _show_draft(script)]
        again += ["The script editor asks for these changes. Keep what already works:", wishes]
        try:
            with at_work(job, "script", concept) as delivery:
                better, doubts = _proven_draft(
                    job, concept, "\n".join(again), facts, limits, DRAFTS_AFTER_EDITOR
                )
                delivery.says(
                    "Not used: a line of the new version may lack a proof"
                    if doubts
                    else f"Rewritten after the review. {_summary(better)}"
                )
        except BadScript as error:
            log.warning("The script editor's changes are not used: %s", error)
        else:
            if not doubts:  # a better story is never worth an unproven line
                script = better
    return _result(job, script, facts, flags)


def _summary(script: Draft) -> str:
    count = sum(len(words(line["spoken"])) for line in script.lines)
    who = ", ".join(person["name"] for person in script.characters)
    return f"{len(script.lines)} lines, {count} words{f'. Who speaks: {who}' if who else ''}"


def _proven_draft(
    job: Job,
    concept: Concept,
    base: str,
    facts: dict[int, dict],
    limits: tuple[int, int],
    drafts: int,
) -> tuple[Draft, dict[int, str]]:
    """A draft that follows the rules, with the lines that may still lack a proof."""
    prompt, problems = base, []
    for draft in range(1, drafts + 1):
        answer = job.modules.claude.ask(prompt, _script_schema(concept.dialogue))
        script = _draft(answer, concept.dialogue)
        problems = find_problems(script.lines, facts, limits, script.note)
        if concept.dialogue:
            spots = {spot for place in concept.kit.places.values() for spot in place.spots}
            problems += character_problems(script.characters, script.lines, spots)
            if concept.real_events:
                problems += quote_problems(script.lines, facts)
        flags: dict[int, str] = {}
        if not problems:
            flags = _review(job, concept, script, facts)
            if not flags or draft == drafts:
                return script, flags
            problems = [f"Line {number}: {problem}" for number, problem in flags.items()]
        prompt = "\n".join(
            [
                base,
                "Your last draft:",
                _show_draft(script),
                "Correct these problems:",
                _list(problems),
            ]
        )
    raise BadScript(f"The script still breaks a rule. {problems[0]} Try again")


def usable_facts(checked: Mapping[str, Any], by_hand: Mapping[int, str]) -> dict[int, dict]:
    """The facts that a script may use, with their numbers, including those the owner checked."""
    facts = {}
    for number, claim in enumerate(checked["claims"], 1):
        if claim["label"] in USABLE:
            facts[number] = claim
        elif number in by_hand:
            facts[number] = claim | {
                "label": "confirmed",
                "note": f"Checked by you: {by_hand[number]}",
            }
    return facts


def word_limits(concept: Concept) -> tuple[int, int]:
    return round(concept.shortest * SLOWEST), round(concept.longest * WORDS_PER_SECOND)


# --- Questions to Claude ----------------------------------------------------------------------


def _writing_prompt(job: Job, concept: Concept, story, facts, limits) -> str:
    parts = [
        _brief(concept, story),
        _rules(concept),
        storytelling.for_script(concept.real_events),
        f"- Write 4 to {MOST_LINES} lines, with {limits[0]} to {limits[1]} spoken words in all.\n",
        request(job),
        *_fact_list(facts),
    ]
    parts.append(for_prompt(job.lessons))
    if job.feedback:
        if job.history:
            parts.append(
                "The owner refused this script:\n"
                + _show(
                    job.history[-1]["lines"],
                    job.history[-1].get("source_note", ""),
                    job.history[-1].get("characters", ()),
                )
            )
        parts.append(f"The owner asked for:\n{job.feedback}\n")
    return "\n".join(parts)


def _rules(concept: Concept) -> str:
    if concept.real_events:
        return RULES + (DIALOGUE + DIALOGUE_FACTS if concept.dialogue else "")
    telling = "" if concept.dialogue else NARRATOR_TELLS
    return STORY_RULES.format(telling=telling) + (DIALOGUE if concept.dialogue else "")


def _fact_list(facts: Mapping[int, Mapping[str, Any]]) -> list[str]:
    return ["FACTS", show_facts(facts)] if facts else []


def _brief(concept: Concept, story: Mapping[str, Any]) -> str:
    details = {name: story[name] for name in ("title", "story", "opening", "end_point")}
    return f"{concept.prompt('script', **details)}\n{concept.world(universe.WRITING)}"


def _edit(job: Job, concept: Concept, story, script: Draft, facts) -> str:
    """The changes that the script editor asks for, or nothing."""
    truth = EDITOR_FACTS if concept.real_events else EDITOR_INVENTED
    parts = [EDITOR.format(truth=truth), storytelling.for_editor(concept.real_events)]
    parts += ["THE BRIEF THAT THE WRITER GOT", _brief(concept, story)]
    parts += [*_fact_list(facts), "SCRIPT", _show_draft(script), for_prompt(job.lessons)]
    if concept.dialogue and concept.real_events:
        parts.insert(1, "- The words of a real person are copied from a source, and are fixed.\n")
    if job.feedback:
        parts.append(f"The owner asked for this, which wins over your notes:\n{job.feedback}\n")
    wish = fields({"line": {"type": "integer"}, "problem": TEXT, "change": TEXT})
    with at_work(job, "editor", concept) as delivery:
        answer = job.modules.claude.ask("\n".join(parts), fields({"notes": list_of(wish)}))
        notes = _notes(answer, len(script.lines))
        delivery.says(f"Asked for changes: {' '.join(notes)}" if notes else "No change needed")
    return _list(notes) if notes else ""


def _notes(answer: Any, lines: int) -> list[str]:
    try:
        found = [
            (int(item["line"]), item["problem"].strip(), item["change"].strip())
            for item in answer["notes"]
        ]
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        log.warning("The script editor's answer cannot be read: %r", error)
        return []  # the script is proven, so it can be used as it is
    return [
        f"{f'Line {line}' if 1 <= line <= lines else 'Whole script'}: {problem} {change}"
        for line, problem, change in found
        if change
    ][:MOST_NOTES]


def _review(job: Job, concept: Concept, script: Draft, facts) -> dict[int, str]:
    prompt = "\n".join(
        [
            REVIEW if concept.real_events else STORY_REVIEW,
            REVIEW_DIALOGUE if concept.real_events and script.characters else "",
            *_fact_list(facts),
            "SCRIPT",
            _show_draft(script),
        ]
    )
    problem = fields({"line": {"type": "integer"}, "problem": TEXT})
    answer = job.modules.claude.ask(prompt, fields({"problems": list_of(problem)}))
    try:
        found = {item["line"]: str(item["problem"]).strip() for item in answer["problems"]}
    except (KeyError, TypeError) as error:
        raise BadScript("The script could not be reviewed. Try again") from error
    return {
        number: text for number, text in found.items() if 1 <= number <= len(script.lines) and text
    }


def _script_schema(dialogue: bool) -> dict[str, Any]:
    line = {
        "spoken": TEXT,
        "on_screen": TEXT,
        "facts": list_of({"type": "integer"}),
        "not_a_fact_because": TEXT,
    }
    if not dialogue:
        return fields({"source_note": TEXT, "lines": list_of(fields(line))})
    person = fields({"id": TEXT, "name": TEXT, "who": TEXT})
    lines = list_of(fields({"speaker": TEXT} | line))
    return fields({"source_note": TEXT, "characters": list_of(person), "lines": lines})


def show_facts(facts: Mapping[int, Mapping[str, Any]]) -> str:
    shown = []
    for number, fact in facts.items():
        shown.append(f"{number}. {fact['text']}")
        if fact["wording"]:
            shown.append(f'   Must say: "{fact["wording"]}"')
        for source in fact["sources"]:
            name = "Passage" if source["verdict"] == "supports" else "Passage against it"
            shown.append(f'   {name}: "{source["passage"]}"')
    return "\n".join(shown) + "\n"


def _show_draft(script: Draft) -> str:
    return _show(script.lines, script.note, script.characters)


def _show(
    lines: Sequence[Mapping[str, Any]], note: str, characters: Sequence[Mapping[str, str]] = ()
) -> str:
    shown = [f"Source note: {json.dumps(note)}"]
    shown += [f"Character {who['id']}: {who['name']}. {who['who']}" for who in characters]
    for number, line in enumerate(lines, 1):
        proof = f"facts {line['facts']}" if line["facts"] else "not a fact"
        spoken, on_screen = json.dumps(line["spoken"]), json.dumps(line["on_screen"])
        who = "" if speaker(line) == NARRATOR else f" by {speaker(line)}"
        shown.append(f"{number}. spoken{who}: {spoken}, on screen: {on_screen}, {proof}")
    return "\n".join(shown) + "\n"


# --- The rules that the code checks -----------------------------------------------------------


def _draft(answer: Any, dialogue: bool) -> Draft:
    try:
        lines = [
            {
                "spoken": line["spoken"].strip(),
                "on_screen": line["on_screen"].strip(),
                "facts": sorted({number for number in line["facts"] if type(number) is int}),
                "not_a_fact_because": line["not_a_fact_because"].strip(),
            }
            | ({"speaker": line["speaker"].strip()} if dialogue else {})
            for line in answer["lines"]
        ]
        characters = [
            {name: " ".join(person[name].split()) for name in ("id", "name", "who")}
            for person in (answer["characters"] if dialogue else ())
        ]
        return Draft(answer["source_note"].strip(), lines, characters)
    except (KeyError, TypeError, AttributeError) as error:
        raise BadScript("Claude's script is incomplete. Try again") from error


def find_problems(
    lines: Sequence[Mapping[str, Any]],
    facts: Mapping[int, Mapping[str, Any]],
    limits: tuple[int, int],
    note: str = "",
) -> list[str]:
    problems = []
    if len(note.split()) > NOTE_WORDS:
        problems.append(f"The source note has more than {NOTE_WORDS} words.")
    if sum(bool(line["on_screen"]) for line in lines) > MOST_EXTRA_TEXTS:
        problems.append(f"More than {MOST_EXTRA_TEXTS} lines have an extra text on the screen.")
    if not 1 <= len(lines) <= MOST_LINES:
        problems.append(f"The script has {len(lines)} lines; write 4 to {MOST_LINES}.")
    total = count_words(lines)
    if not limits[0] <= total <= limits[1]:
        problems.append(f"The script has {total} spoken words; write {limits[0]} to {limits[1]}.")
    for number, line in enumerate(lines, 1):
        problems += [f"Line {number} {problem}" for problem in line_problems(line, facts, note)]
    return problems


def line_problems(
    line: Mapping[str, Any], facts: Mapping[int, Mapping[str, Any]], note: str
) -> list[str]:
    if not line["spoken"] and not line["on_screen"]:
        return ["is empty."]
    problems = []
    unknown = [number for number in line["facts"] if number not in facts]
    if unknown:
        problems.append(f"uses facts that are not in the list: {unknown}.")
    if not line["facts"] and not line["not_a_fact_because"]:
        problems.append("has no fact, and does not explain why it is not a fact.")
    for fact in (facts[number] for number in line["facts"] if number in facts):
        if fact["wording"] and not _says(line, note, fact["wording"]):
            problems.append(
                f'uses fact "{fact["text"]}", so the words "{fact["wording"]}" must be in the'
                " source note or on the screen."
            )
    if len(line["on_screen"].split()) > 8:
        problems.append("has more than 8 words on the screen.")
    passages = [
        source["passage"]
        for number in line["facts"]
        if number in facts
        for source in facts[number]["sources"]
    ]
    for quote in quotes(f"{line['spoken']}\n{line['on_screen']}"):
        if not any(_within(quote, passage) for passage in passages):
            problems.append(f'quotes words that are in no passage: "{quote}".')
    return problems


def quote_problems(
    lines: Sequence[Mapping[str, Any]], facts: Mapping[int, Mapping[str, Any]]
) -> list[str]:
    """A real person only says words that a page really has."""
    problems = []
    for number, line in enumerate(lines, 1):
        if speaker(line) == NARRATOR or not line["spoken"]:
            continue
        passages = [
            source["passage"]
            for fact in line["facts"]
            if fact in facts
            for source in facts[fact]["sources"]
            if source["verdict"] == "supports"
        ]
        if not any(_within(line["spoken"], passage) for passage in passages):
            problems.append(
                f"Line {number} makes {speaker(line)} say words that are in no passage of its"
                " facts. Copy them exactly, or let the narrator tell it."
            )
    return problems


def quotes(text: str) -> list[str]:
    """What stands between quotation marks. An apostrophe is not a quotation mark."""
    found = re.findall(r"[\"“”„«]([^\"“”„«»\n]+)[\"”“»]", text)
    found += re.findall(r"(?<!\w)['‘]([^'‘’\n]+(?:['’]\w+[^'‘’\n]*)*)['’](?!\w)", text)
    return [quote.strip() for quote in found if words(quote)]


def _says(line: Mapping[str, Any], note: str, wording: str) -> bool:
    return any(_within(wording, text) for text in (note, line["spoken"], line["on_screen"]))


def _within(part: str, whole: str) -> bool:
    return f" {' '.join(words(part))} " in f" {' '.join(words(whole))} "


def count_words(lines: Sequence[Mapping[str, Any]]) -> int:
    return sum(len(line["spoken"].split()) for line in lines)


def _result(job: Job, script: Draft, facts, flags: Mapping[int, str]) -> dict[str, Any]:
    """The script, with a copy of the facts it uses, so that it can always be explained."""
    lines, note = script.lines, script.note
    named = [
        {"id": f"line-{number}", **line, "warning": flags.get(number, "")}
        for number, line in enumerate(lines, 1)
    ]
    # One text file per language; the shots will refer to the lines by their id.
    texts = {line["id"]: {name: line[name] for name in ("spoken", "on_screen")} for line in named}
    texts["source-note"] = {"on_screen": note}
    folder = job.folder / "text"
    folder.mkdir()
    (folder / f"{job.project.language}.json").write_text(
        json.dumps(texts, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    used = sorted({number for line in lines for number in line["facts"]})
    return {
        "language": job.project.language,
        "source_note": note,
        "characters": script.characters,
        "lines": named,
        "facts": {str(number): facts[number] for number in used},
        "words": count_words(lines),
        "seconds": round(count_words(lines) / WORDS_PER_SECOND),
    }


def _list(lines: Sequence[str]) -> str:
    return "\n".join(f"- {line}" for line in lines)
