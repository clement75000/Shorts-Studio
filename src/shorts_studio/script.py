"""Writes the script from checked facts only.

Claude writes, the code checks the rules, and a second question to Claude looks for facts that
have no proof. Mistakes go back to Claude; what is left is shown to the owner, who decides.
"""

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

from shorts_studio.concepts import Concept
from shorts_studio.facts import USABLE, words
from shorts_studio.schemas import TEXT, fields, list_of
from shorts_studio.worker import Job

DRAFTS = 3
MOST_LINES = 12
WORDS_PER_SECOND = 2.5  # calm narration; the real length comes from the voice
SLOWEST = 2.0

RULES = """
Rules:

- Use only the numbered facts below. The direction above is only a direction: it may contain
  things that turned out to be unproven, so leave out anything that is not in the facts.
- Every line gives the numbers of all the facts it relies on. A line may be an atmosphere, a
  question or a transition only if it states nothing about the real world that could be false: no
  name, date, place, number, action, weather or feeling of a real person. Then give no fact
  number, and explain in "not_a_fact_because" why nothing in it could be false.
- A fact with a "must say" text: its line must contain exactly those words, spoken or on screen.
- Never invent quotes. Use quotation marks only for words copied exactly from a passage.
- Suggest danger, never show it: no wounds, blood, bodies or description of killing.
- "spoken" is the narration. "on_screen" is a short text of at most 8 words, or empty.
"""

REVIEW = """
You check the script of a history video before it is made. Be suspicious: the viewers will believe
every word.

For each line, compare the words with the facts whose numbers it gives, and with their passages.
Report a line if:

- it says something about the real world that its facts and passages do not prove, even a small
  detail such as a sound, a time of day, a colour, a movement or a feeling;
- it makes something sound more certain than the facts do;
- it is marked as "not a fact" but states something that could be false;
- it describes violence openly.

Do not report style. Report nothing if everything is proven.
"""


class BadScript(Exception):
    """Claude did not manage to follow the rules. Another try usually works."""


def write_script(job: Job, concept: Concept) -> Any:
    story = job.results["idea"]["ideas"][job.choices["idea"]]
    facts = usable_facts(job.results["fact_check"], job.confirmed_by_owner)
    limits = word_limits(concept)
    base = _writing_prompt(job, concept, story, facts, limits)
    prompt, problems = base, []
    for draft in range(1, DRAFTS + 1):
        lines = _lines(job.modules.claude.ask(prompt, _script_schema()))
        problems = find_problems(lines, facts, limits)
        flags: dict[int, str] = {}
        if not problems:
            flags = _review(job, lines, facts)
            if not flags or draft == DRAFTS:
                return _result(job, lines, facts, flags)
            problems = [f"Line {number}: {problem}" for number, problem in flags.items()]
        prompt = "\n".join(
            [base, "Your last draft:", _show(lines), "Correct these problems:", _list(problems)]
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
    details = {name: story[name] for name in ("title", "story", "opening", "end_point")}
    parts = [
        concept.prompt("script", **details),
        RULES,
        f"- Write 4 to {MOST_LINES} lines, with {limits[0]} to {limits[1]} spoken words in all.\n",
        "FACTS",
        _show_facts(facts),
    ]
    if job.feedback:
        if job.history:
            parts.append("The owner refused this script:\n" + _show(job.history[-1]["lines"]))
        parts.append(f"The owner asked for:\n{job.feedback}\n")
    return "\n".join(parts)


def _review(job: Job, lines: Sequence[Mapping[str, Any]], facts) -> dict[int, str]:
    prompt = "\n".join([REVIEW, "FACTS", _show_facts(facts), "SCRIPT", _show(lines)])
    problem = fields({"line": {"type": "integer"}, "problem": TEXT})
    answer = job.modules.claude.ask(prompt, fields({"problems": list_of(problem)}))
    try:
        found = {item["line"]: str(item["problem"]).strip() for item in answer["problems"]}
    except (KeyError, TypeError) as error:
        raise BadScript("The script could not be reviewed. Try again") from error
    return {number: text for number, text in found.items() if 1 <= number <= len(lines) and text}


def _script_schema() -> dict[str, Any]:
    line = fields(
        {
            "spoken": TEXT,
            "on_screen": TEXT,
            "facts": list_of({"type": "integer"}),
            "not_a_fact_because": TEXT,
        }
    )
    return fields({"lines": list_of(line)})


def _show_facts(facts: Mapping[int, Mapping[str, Any]]) -> str:
    shown = []
    for number, fact in facts.items():
        shown.append(f"{number}. {fact['text']}")
        if fact["wording"]:
            shown.append(f'   Must say: "{fact["wording"]}"')
        for source in fact["sources"]:
            name = "Passage" if source["verdict"] == "supports" else "Passage against it"
            shown.append(f'   {name}: "{source["passage"]}"')
    return "\n".join(shown) + "\n"


def _show(lines: Sequence[Mapping[str, Any]]) -> str:
    shown = []
    for number, line in enumerate(lines, 1):
        proof = f"facts {line['facts']}" if line["facts"] else "not a fact"
        spoken, on_screen = json.dumps(line["spoken"]), json.dumps(line["on_screen"])
        shown.append(f"{number}. spoken: {spoken}, on screen: {on_screen}, {proof}")
    return "\n".join(shown) + "\n"


# --- The rules that the code checks -----------------------------------------------------------


def _lines(answer: Any) -> list[dict[str, Any]]:
    try:
        return [
            {
                "spoken": line["spoken"].strip(),
                "on_screen": line["on_screen"].strip(),
                "facts": sorted({number for number in line["facts"] if type(number) is int}),
                "not_a_fact_because": line["not_a_fact_because"].strip(),
            }
            for line in answer["lines"]
        ]
    except (KeyError, TypeError, AttributeError) as error:
        raise BadScript("Claude's script is incomplete. Try again") from error


def find_problems(
    lines: Sequence[Mapping[str, Any]],
    facts: Mapping[int, Mapping[str, Any]],
    limits: tuple[int, int],
) -> list[str]:
    problems = []
    if not 1 <= len(lines) <= MOST_LINES:
        problems.append(f"The script has {len(lines)} lines; write 4 to {MOST_LINES}.")
    total = count_words(lines)
    if not limits[0] <= total <= limits[1]:
        problems.append(f"The script has {total} spoken words; write {limits[0]} to {limits[1]}.")
    for number, line in enumerate(lines, 1):
        problems += [f"Line {number} {problem}" for problem in _line_problems(line, facts)]
    return problems


def _line_problems(line: Mapping[str, Any], facts: Mapping[int, Mapping[str, Any]]) -> list[str]:
    if not line["spoken"] and not line["on_screen"]:
        return ["is empty."]
    problems = []
    unknown = [number for number in line["facts"] if number not in facts]
    if unknown:
        problems.append(f"uses facts that are not in the list: {unknown}.")
    if not line["facts"] and not line["not_a_fact_because"]:
        problems.append("has no fact, and does not explain why it is not a fact.")
    for fact in (facts[number] for number in line["facts"] if number in facts):
        if fact["wording"] and not _says(line, fact["wording"]):
            problems.append(f'must contain the words "{fact["wording"]}".')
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


def quotes(text: str) -> list[str]:
    """What stands between quotation marks. An apostrophe is not a quotation mark."""
    found = re.findall(r"[\"“”„«]([^\"“”„«»\n]+)[\"”“»]", text)
    found += re.findall(r"(?<!\w)['‘]([^'‘’\n]+(?:['’]\w+[^'‘’\n]*)*)['’](?!\w)", text)
    return [quote.strip() for quote in found if words(quote)]


def _says(line: Mapping[str, Any], wording: str) -> bool:
    return any(_within(wording, line[place]) for place in ("spoken", "on_screen"))


def _within(part: str, whole: str) -> bool:
    return f" {' '.join(words(part))} " in f" {' '.join(words(whole))} "


def count_words(lines: Sequence[Mapping[str, Any]]) -> int:
    return sum(len(line["spoken"].split()) for line in lines)


def _result(job: Job, lines, facts, flags: Mapping[int, str]) -> dict[str, Any]:
    """The script, with a copy of the facts it uses, so that it can always be explained."""
    named = [
        {"id": f"line-{number}", **line, "warning": flags.get(number, "")}
        for number, line in enumerate(lines, 1)
    ]
    # One text file per language; the shots will refer to the lines by their id.
    texts = {line["id"]: {name: line[name] for name in ("spoken", "on_screen")} for line in named}
    folder = job.folder / "text"
    folder.mkdir()
    (folder / f"{job.project.language}.json").write_text(
        json.dumps(texts, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    used = sorted({number for line in lines for number in line["facts"]})
    return {
        "language": job.project.language,
        "lines": named,
        "facts": {str(number): facts[number] for number in used},
        "words": count_words(lines),
        "seconds": round(count_words(lines) / WORDS_PER_SECOND),
    }


def _list(lines: Sequence[str]) -> str:
    return "\n".join(f"- {line}" for line in lines)
