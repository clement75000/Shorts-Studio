"""What the screenwriting-storytelling skill teaches: ideas, scripts and pictures that tell a story.

The skill is the owner's own, see `skills.py`. It never wins over the facts: a script
that tells a better story still passes the same checks.
"""

from shorts_studio.skills import Skill

SKILL = Skill("story", "screenwriting-storytelling")
FOR_CONCEPT = ("dramatic-construction", "short-form-storytelling")
FOR_IDEAS = ("dramatic-construction",)
FOR_SCRIPT = ("short-form-storytelling", "dramatic-construction")
FOR_EDITOR = ("script-review", "short-form-storytelling")
FOR_SHOTS = ("visual-storytelling",)
FOR_DETAILS = ("short-form-storytelling",)

ADVICE = """\
This is general advice from a screenwriter. The rules, the style and the facts of this video win
over it.
"""
REAL_EVENTS = """\
- These are real events. Never add or change a fact, a motive, a feeling, an object or words of a
  real person to make the story better.
- A real death or attack may be named, and is only suggested. Where the advice asks to replace
  violence by another event, ignore it: that would be false history.
"""
INVENTED = """\
- The story is invented. It shows no real person, and states nothing about the real world as true.
"""


def for_concept() -> str:
    """Before it is decided whether the stories are real, so with the limits of both kinds."""
    limits = f"If the stories are real:\n{REAL_EVENTS}\nIf they are invented:\n{INVENTED}"
    return f"WHAT MAKES A SHORT STORY WORK\n{ADVICE}\n{limits}\n{SKILL.pages(FOR_CONCEPT)}"


def for_ideas(real_events: bool) -> str:
    return _guide("HOW TO FIND THE DRAMA IN A STORY", FOR_IDEAS, real_events)


def for_script(real_events: bool) -> str:
    return _guide("HOW TO TELL A SHORT STORY", FOR_SCRIPT, real_events)


def for_editor(real_events: bool) -> str:
    return _guide("HOW TO REVIEW A SCRIPT", FOR_EDITOR, real_events)


def for_shots(real_events: bool) -> str:
    return _guide("HOW PICTURES TELL A STORY", FOR_SHOTS, real_events)


def for_details(real_events: bool) -> str:
    return _guide("HOW TO MAKE SOMEONE WANT TO WATCH", FOR_DETAILS, real_events)


def _guide(title: str, names: tuple[str, ...], real_events: bool) -> str:
    limits = REAL_EVENTS if real_events else INVENTED
    return f"{title}\n{ADVICE}\n{limits}\n{SKILL.pages(names)}"
