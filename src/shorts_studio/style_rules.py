"""Makes the visual rules of a universe say the same as its saved style.

A universe may say "no textures" while the style that the owner chose gives everything a fine
grain. Claude would then get two opposite orders. So before the first pictures in a new style,
Claude proposes other words for the visual rules only. The story, the essential anchors and the
prohibitions stay out of its reach. The skill's script checks the result and gives the universe a
new version, as for every other change.
"""

import json
import shutil
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from shorts_studio import universe_tool
from shorts_studio.concepts import Concept
from shorts_studio.lessons import for_prompt
from shorts_studio.schemas import TEXT, fields, list_of
from shorts_studio.skill_log import RULES, at_work
from shorts_studio.styles import FOLDER as STYLES
from shorts_studio.styles import RULES_FILE, Style
from shorts_studio.universe_tool import SKILL
from shorts_studio.worker import Job

DRAFTS = 3
PAGES = ("visual-language", "consistency-validation")
# What a style may change. Everything else belongs to the story and to the identity.
VISUAL = (
    "visual",
    "characterDesign",
    "costume.materials",
    "environment",
    "objectDesign.materials",
    "motion.frameRate",
    "motion.technique",
    "identity.constraints",
)
# Copies of the owner's folder that the skill does not know.
OURS = (STYLES, "parts")

PROMPT = """
You keep the rules of a series of short vertical videos. The owner chose a new visual style for it.
Change the visual rules of its universe that contradict this style, and no other rule.

- "path" is one of the paths below, written exactly, and "value" its new text.
- The style wins over the visual rules. The essential anchors, the prohibitions and the story win
  over the style, and you cannot change them: write rules that respect them all.
- Change as few rules as you can. A rule that the style does not contradict stays as it is, even if
  you could write it better. Give an empty list if nothing contradicts it.
- Decide, don't describe: a reviewer must be able to fail a picture with your rule. Everything is
  built with code in Blender, on a graphics card with 6 GB, and must stay quick to render.
- Name no person, place, date or story.
- "why" is one plain sentence for the owner, who knows nothing about 3D: what it contradicted.
"""


class BadRules(Exception):
    """Claude did not manage to change the rules. Another try usually works."""


def match(job: Job, concept: Concept) -> bool:
    """Changes the installed universe if its rules were not compared with the style yet.

    Returns whether something was written, so that the concept must be loaded again.
    """
    universe, style = concept.universe, concept.saved_style
    if universe is None or style is None or universe.rules_for == style.version:
        return False
    with at_work(job, RULES, concept) as delivery:
        folder, changes = _change(job, concept, style)
        if changes:
            _install(folder, universe.folder, _backups(job) / f"{universe.id}-{universe.version}")
        note = {"style": style.version, "changes": changes}
        _write(universe.folder / STYLES / RULES_FILE, json.dumps(note, ensure_ascii=False))
        delivery.says(
            f"Changed {len(changes)} visual rules of the universe for the style {style.name}."
            if changes
            else f"The rules of the universe already fit the style {style.name}."
        )
    return True


def _backups(job: Job) -> Path:
    return job.folder.parents[3] / "backups" / "universes"


def _change(job: Job, concept: Concept, style: Style) -> tuple[Path, list[dict[str, str]]]:
    """A checked copy of the universe with the new rules, and what changed in it."""
    installed = concept.universe.folder
    canon = json.loads((installed / "universe.json").read_text(encoding="utf-8"))
    allowed = {path: value for part in VISUAL for path, value in _texts(canon, part)}
    base = question = _prompt(job, style, canon, allowed)
    change = fields({"path": TEXT, "value": TEXT, "why": TEXT})
    problems: list[str] = []
    for draft in range(1, DRAFTS + 1):
        answer = job.modules.claude.ask(question, fields({"changes": list_of(change)}))
        given = answer["changes"]
        problems = _find_problems(given, allowed)
        folder = job.folder / f"rules-{draft}" / installed.name
        if not problems:
            changes = [
                {**item, "before": allowed[item["path"]], "value": item["value"].strip()}
                for item in given
                if item["value"].strip() != allowed[item["path"]]
            ]
            if not changes:
                return folder, []
            shutil.copytree(installed, folder, ignore=shutil.ignore_patterns(*OURS))
            new = json.loads(json.dumps(canon))
            for item in changes:
                _put(new, item["path"], item["value"])
            _write(folder / "universe.json", json.dumps(new, ensure_ascii=False, indent=2))
            problems, _ = universe_tool.check(folder)
        if not problems:
            universe_tool.publish(folder, f"Visual rules for the style {style.name}")
            return folder, changes
        listed = "\n".join(f"- {problem}" for problem in problems)
        question = (
            f"{base}\nYour last answer:\n{json.dumps(given, ensure_ascii=False)}\n"
            f"Correct these problems, and give the whole list again:\n{listed}\n"
        )
    raise BadRules(f"The rules of the universe still do not fit the style: {problems[0]}")


def _find_problems(given: list[dict[str, str]], allowed: Mapping[str, str]) -> list[str]:
    paths = [item["path"] for item in given]
    problems = [f"{path} is not one of the paths." for path in paths if path not in allowed]
    problems += [f"{path} is there twice." for path in {p for p in paths if paths.count(p) > 1}]
    return problems + [f"{i['path']} has no text." for i in given if not i["value"].strip()]


def _texts(canon: Any, path: str) -> Iterator[tuple[str, str]]:
    """Every text under a path, such as ("visual.color.rules.avoid.0", "Pure black")."""
    found = canon
    for key in path.split("."):
        found = found.get(key) if isinstance(found, dict) else None
    yield from _walk(found, path)


def _walk(found: Any, path: str) -> Iterator[tuple[str, str]]:
    if isinstance(found, str):
        yield path, found
    elif isinstance(found, dict | list):
        items = found.items() if isinstance(found, dict) else enumerate(found)
        for key, value in items:
            yield from _walk(value, f"{path}.{key}")


def _put(canon: Any, path: str, value: str) -> None:
    *way, last = path.split(".")
    for key in way:
        canon = canon[int(key)] if isinstance(canon, list) else canon[key]
    canon[int(last) if isinstance(canon, list) else last] = value


def _install(made: Path, installed: Path, backup: Path) -> None:
    """Puts the new files in place of the old ones, which are kept in the backups."""
    if not backup.exists():
        shutil.copytree(installed, backup, ignore=shutil.ignore_patterns(*OURS))
    try:
        _copy_over(made, installed)
    except BaseException:
        _copy_over(backup, installed)  # half of a version would not load
        raise


def _copy_over(source: Path, target: Path) -> None:
    for path in sorted(source.rglob("*")):
        if path.is_file():
            place = target / path.relative_to(source)
            place.parent.mkdir(parents=True, exist_ok=True)
            new = place.with_name(f"{place.name}.new")
            shutil.copyfile(path, new)
            new.replace(place)


def _write(path: Path, text: str) -> None:
    new = path.with_name(f"{path.name}.new")
    new.write_text(text, encoding="utf-8")
    new.replace(path)


def _prompt(job: Job, style: Style, canon: Mapping[str, Any], allowed: Mapping[str, str]) -> str:
    fixed = {name: canon.get(name) for name in ("anchors", "forbidden")}
    return "\n".join(
        [
            PROMPT,
            f"THE NEW STYLE: {style.name}\n{style.look}\n\n{style.guide}\n",
            "WHAT YOU CANNOT CHANGE",
            json.dumps(fixed, ensure_ascii=False),
            "\nTHE VISUAL RULES, BY PATH",
            *(f"{path}: {json.dumps(text, ensure_ascii=False)}" for path, text in allowed.items()),
            "\nGUIDES",
            SKILL.pages(PAGES),
            for_prompt(job.lessons),
        ]
    )
