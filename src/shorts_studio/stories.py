"""The story finder: a theme goes in, and scored ideas come out."""

import json
from collections.abc import Sequence
from typing import Any

from shorts_studio import storytelling, universe
from shorts_studio.concepts import Concept, Criterion
from shorts_studio.lessons import for_prompt
from shorts_studio.schemas import fields, list_of
from shorts_studio.skill_log import at_work
from shorts_studio.worker import Job

IDEAS = 5
HIGHEST_MARK = 10
TEXTS = {
    "title": "A short, honest title",
    "story": "What happens in the video, in two or three sentences",
    "opening": "What the viewer sees and hears in the first two seconds",
    "end_point": "The precise moment at which the countdown reaches zero",
    "caution": "What is uncertain, disputed or legend, and must be checked. Say so if unsure",
}
# For invented stories, which have no fact to check and may have no countdown.
STORY_TEXTS = TEXTS | {
    "end_point": "The precise last moment of the video, as the viewer sees it",
    "caution": "What could be hard to understand without explanation, or hard to build in 3D",
}
NEVER_INVENT = """\
- Never invent facts, quotes, names or dates. If you are not sure, say so under "caution"."""
INVENTED = """\
- Every story is invented. Use no real person, brand or event, and no character that already
  exists somewhere else."""
# The same for every concept, whatever its own prompt says.
RULES = f"""
Rules:

- Suggest exactly {IDEAS} ideas, each with a distinct story.
{{truth}}
- Do not suggest an idea that is close to one from the lists below.
- Mark each idea from 0 to {HIGHEST_MARK} on every question, with a short reason. Be strict and use
  the whole scale: these marks help the owner choose.
- Write in plain English.
"""


class BadAnswer(Exception):
    """Claude's ideas are incomplete. Trying again usually helps."""


def use_theme(job: Job) -> Any:
    """Takes the place of the market study until it exists (phase 5)."""
    return {"theme": job.project.theme}


def find_stories(job: Job, concept: Concept) -> Any:
    with at_work(job, "ideas", concept) as delivery:
        answer = job.modules.claude.ask(build_prompt(job, concept), schema(concept))
        ideas = score(answer, concept.scoring)
        best = ideas[0]
        delivery.says(f"{len(ideas)} ideas. The best: “{best['title']}”, {best['score']} of 100")
    return {"ideas": ideas}


def build_prompt(job: Job, concept: Concept) -> str:
    parts = [
        concept.prompt(
            "idea", theme=job.project.theme, shortest=concept.shortest, longest=concept.longest
        ),
        RULES.format(truth=NEVER_INVENT if concept.real_events else INVENTED),
        concept.world(universe.WRITING),
        storytelling.for_ideas(concept.real_events),
        "Questions to mark:\n" + _list(f"{c.name}: {c.question}" for c in concept.scoring),
    ]
    if job.other_titles:
        parts.append("Videos already chosen:\n" + _list(job.other_titles))
    suggested = [idea["title"] for output in job.history for idea in output["ideas"]]
    if suggested:
        parts.append("Ideas already suggested to the owner:\n" + _list(suggested))
    parts.append(for_prompt(job.lessons))
    if job.feedback:
        parts.append(f"The owner refused the last ideas and asked for:\n{job.feedback}")
    return "\n".join(parts)


def schema(concept: Concept) -> dict[str, Any]:
    mark = fields(
        {
            "mark": {"type": "integer", "minimum": 0, "maximum": HIGHEST_MARK},
            "reason": {"type": "string"},
        }
    )
    wanted = TEXTS if concept.real_events else STORY_TEXTS
    if concept.countdown is None:
        wanted = wanted | {"end_point": STORY_TEXTS["end_point"]}
    texts = {name: {"type": "string", "description": text} for name, text in wanted.items()}
    marks = {"marks": fields({criterion.name: mark for criterion in concept.scoring})}
    return fields({"ideas": list_of(fields(texts | marks))})


def score(answer: Any, scoring: Sequence[Criterion]) -> list[dict[str, Any]]:
    """Checks Claude's answer and works out each score, best idea first.

    The total is calculated here, not by Claude, so that the weights are always respected.
    """
    ideas = answer.get("ideas") if isinstance(answer, dict) else None
    if not isinstance(ideas, list) or not ideas:
        raise BadAnswer("Claude suggested no idea. Try again")
    best = HIGHEST_MARK * sum(criterion.weight for criterion in scoring)
    scored = []
    for idea in ideas[:IDEAS]:
        try:
            texts = {name: _text(idea[name]) for name in TEXTS}
            marks = [_mark(idea["marks"][criterion.name], criterion) for criterion in scoring]
        except (KeyError, TypeError, ValueError) as error:
            raise BadAnswer(f"One of Claude's ideas is incomplete ({error}). Try again") from error
        total = sum(mark["mark"] * mark["weight"] for mark in marks)
        scored.append(texts | {"score": round(100 * total / best), "marks": marks})
    titles = [idea["title"].casefold() for idea in scored]
    if len(set(titles)) < len(titles):
        raise BadAnswer("Claude suggested the same idea twice. Try again")
    return sorted(scored, key=lambda idea: -idea["score"])


def _text(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("a text is empty")
    return value.strip()


def _mark(value: Any, criterion: Criterion) -> dict[str, Any]:
    mark = value["mark"]
    if type(mark) is not int or not 0 <= mark <= HIGHEST_MARK:
        raise ValueError(f"the mark for {criterion.name} is {json.dumps(mark)}")
    reason = _text(value["reason"])
    return {
        "name": criterion.name,
        "question": criterion.question,
        "weight": criterion.weight,
        "mark": mark,
        "reason": reason,
    }


def _list(lines) -> str:
    return "\n".join(f"- {line}" for line in lines) + "\n"
