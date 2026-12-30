"""What the screenwriting-storytelling skill teaches: ideas, scripts and pictures that tell a story.

The skill is the owner's own, see `skills.py`. It never wins over the facts: a script
that tells a better story still passes the same checks.
"""

from shorts_studio.skills import Skill

SKILL = Skill("story", "screenwriting-storytelling")
FOR_IDEAS = ("dramatic-construction",)
FOR_SCRIPT = ("short-form-storytelling", "dramatic-construction")
FOR_EDITOR = ("script-review", "short-form-storytelling")
FOR_SHOTS = ("visual-storytelling",)
FOR_DETAILS = ("short-form-storytelling",)

LIMITS = """\
This is general advice from a screenwriter. The rules, the style and the facts of this video win
over it.

- These are real events. Never add or change a fact, a motive, a feeling, an object or words of a
  real person to make the story better.
- A real death or attack may be named, and is only suggested. Where the advice asks to replace
  violence by another event, ignore it: that would be false history.
"""


def for_ideas() -> str:
    return _guide("HOW TO FIND THE DRAMA IN A STORY", FOR_IDEAS)


def for_script() -> str:
    return _guide("HOW TO TELL A SHORT STORY", FOR_SCRIPT)


def for_editor() -> str:
    return _guide("HOW TO REVIEW A SCRIPT", FOR_EDITOR)


def for_shots() -> str:
    return _guide("HOW PICTURES TELL A STORY", FOR_SHOTS)


def for_details() -> str:
    return _guide("HOW TO MAKE SOMEONE WANT TO WATCH", FOR_DETAILS)


def _guide(title: str, names: tuple[str, ...]) -> str:
    return f"{title}\n{LIMITS}\n{SKILL.pages(names)}"
