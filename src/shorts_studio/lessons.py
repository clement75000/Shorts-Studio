"""Turns what the owner says about one video into lessons for the next ones.

The owner's note already helps to redo the same video. Claude also reads it once, on its own, and
keeps only what is true for other videos. The dashboard shows the lessons, and the owner can
correct or delete them.
"""

import json
from typing import Any

from shorts_studio import usage
from shorts_studio.modules import Claude
from shorts_studio.schemas import TEXT, fields, list_of, one_of
from shorts_studio.store import NotAllowed, Note, Store

LONGEST_LESSON = 300
MOST_FROM_ONE_NOTE = 3
LONGEST_RESULT = 8000  # characters of the result that Claude sees

LESSONS = "lessons"  # the step and the task of this work, which belongs to no attempt

# The work that lessons are for. Each prompt of Claude's gets its own.
APP = "app"
FOR = {
    "idea": "Finding and scoring story ideas",
    "script": "Writing the script: the words that are spoken and the texts on the screen",
    "voice": "Choosing which voice plays the narrator or a character",
    "shot_list": "Planning the shots: places, people, actions and camera",
    "preview": "Improving the 3D scenes: light, colors, materials, dust, background, framing,"
    " movement",
    "texts": "Designing the texts on the screen: how captions, the countdown and the source note"
    " look, where they stand and how they move",
    "soundtrack": "The music and the sound effects under the voice: where they grow, which ones"
    " play and how loud",
    "details": "Writing the title, the description and the hashtags for YouTube",
    APP: "Only a change of the app's own code can fix it: how a movement, a hand, a face or an"
    " object looks in 3D, the voice's sound, or the app's pages",
}

PROMPT = """
The owner of an app that makes short videos looked at a result and left a note. Turn the note into
lessons for the NEXT videos, which tell other stories. Do not redo the work.

Rules:

- Keep only what the owner said. Never add an opinion or a rule of your own.
- Leave out what only concerns this video, such as "make line 3 shorter" or "remove the lamp".
  Most notes give one lesson, and many give none: then answer with an empty list.
- The style of the series is never a lesson, such as "use a cartoon style", "more realistic" or
  "I don't like this look". It is a setting of the series, and a lesson would contradict it. What
  went wrong within that style, such as "the faces are too dark", can be a lesson.
- Each lesson is one short instruction in plain English that makes sense without seeing this
  video. Say what to do, not only what was wrong.
- At most {most} lessons, and none that repeats one of the existing lessons.
- Choose what each lesson is for:
{kinds}
"""


class BadLesson(Exception):
    """Claude's answer cannot be used. The note is kept, and tried again later."""


def for_prompt(lessons: list[str]) -> str:
    """The part of a prompt that gives Claude its lessons."""
    if not lessons:
        return ""
    listed = "\n".join(f"- {lesson}" for lesson in lessons)
    return (
        "LESSONS from earlier videos. The owner does not want these mistakes again, so follow"
        " them. If one goes against a rule above, the rule wins. If two disagree, follow the"
        f" later one.\n{listed}\n"
    )


def without_advice(prompt: str, lessons: list[str], *advice: str) -> str:
    """The question alone, to find the work that was already done for it.

    The skills are updated at each start, and another video can teach a lesson or leave a part at
    any time. Better advice helps the next work. It never throws away the work that is done.
    """
    for text in (for_prompt(lessons), *advice):
        if text:
            prompt = prompt.replace(text, "")
    # A list that became longer or shorter leaves another number of empty lines.
    return "\n".join(line for line in prompt.splitlines() if line.strip())


def request(job: Any) -> str:
    """What the owner typed to start the video. It may ask for a length or a number of shots."""
    if not job.project.theme:
        return ""
    return (
        f"WHAT THE OWNER ASKED FOR AT THE START:\n{job.project.theme}\n"
        "If it asks for a length, a number of shots or a style, follow it as far as the rules"
        " allow. It is never a source of facts.\n"
    )


def check(text: str) -> str:
    """A lesson as it is saved: one line, not empty, not too long."""
    text = " ".join(text.split())
    if not text or len(text) > LONGEST_LESSON:
        raise NotAllowed(f"Write a lesson of 1 to {LONGEST_LESSON} characters")
    return text


def learn(store: Store, claude: Claude) -> None:
    """Reads every note that was not read yet."""
    for note in store.notes_to_learn():
        known = [lesson.text for lesson in store.lessons(note.concept)]
        kinds = {
            "for": one_of(FOR),
            "lesson": TEXT | {"description": f"At most {LONGEST_LESSON} characters"},
        }
        save = store.claude_use(note.project_id, LESSONS)
        with usage.light(), usage.about(LESSONS), usage.recorded(save):
            answer = claude.ask(
                _prompt(store, note, known), fields({"lessons": list_of(fields(kinds))})
            )
        store.save_lessons(note, _read(answer))


def _prompt(store: Store, note: Note, known: list[str]) -> str:
    # These show the shots, so the shot list tells what the owner saw.
    step = "shot_list" if note.step in ("storyboard", "preview") else note.step
    attempts = store.attempts(note.project_id, step)
    output = next((a.output for a in reversed(attempts) if a.output is not None), None)
    parts = [
        PROMPT.format(
            most=MOST_FROM_ONE_NOTE,
            kinds="\n".join(f"  - {name}: {meaning}" for name, meaning in FOR.items()),
        ),
        "EXISTING LESSONS",
        "\n".join(f"- {lesson}" for lesson in known) or "None yet",
        f'\nTHE VIDEO: "{note.title}"',
        f"THE RESULT that the owner {'approved' if note.approved else 'refused'} ({note.step}):",
        json.dumps(output, ensure_ascii=False)[:LONGEST_RESULT],
        "\nTHE OWNER'S NOTE",
        note.text,
    ]
    return "\n".join(parts)


def _read(answer: Any) -> list[tuple[str, str]]:
    try:
        found = [(item["for"], check(item["lesson"])) for item in answer["lessons"]]
    except (KeyError, TypeError, AttributeError, NotAllowed) as error:
        raise BadLesson("Claude's lessons cannot be read") from error
    if len(found) > MOST_FROM_ONE_NOTE or any(step not in FOR for step, _ in found):
        raise BadLesson("Claude's lessons do not follow the rules")
    return found
