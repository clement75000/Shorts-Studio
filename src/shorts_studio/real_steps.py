"""The steps that are really built, with the real tools."""

from collections.abc import Mapping, MutableMapping
from pathlib import Path
from typing import Any

from shorts_studio import (
    art_direction,
    casting,
    concept_step,
    motion,
    part_work,
    publish_kit,
    skills,
    storytelling,
    style_rules,
    universe_step,
    universe_tool,
)
from shorts_studio.blender_engine import Blender
from shorts_studio.claude_code import ClaudeCode
from shorts_studio.composer import SCRIPT, Composer
from shorts_studio.composer import SKILL as MUSIC
from shorts_studio.concepts import Concept, load_concept
from shorts_studio.details import ask_final_approval, write_details
from shorts_studio.edit import edit_video
from shorts_studio.facts import check_facts
from shorts_studio.folders import Folders
from shorts_studio.look_moves import find_ways
from shorts_studio.looks import MOVES, improve_look
from shorts_studio.modules import Modules
from shorts_studio.music_model import AceStep
from shorts_studio.narration import narrate
from shorts_studio.pages import WebPages
from shorts_studio.paths import PRONUNCIATIONS
from shorts_studio.preview import make_preview
from shorts_studio.remotion_engine import Remotion
from shorts_studio.render import render_video
from shorts_studio.script import write_script
from shorts_studio.shots import plan_shots
from shorts_studio.soundtrack import make_soundtrack
from shorts_studio.steps import CONCEPT, CONCEPT_STEPS
from shorts_studio.stories import find_stories, use_theme
from shorts_studio.storyboard import draw_storyboard
from shorts_studio.texts import design_texts
from shorts_studio.voices import ChosenVoice
from shorts_studio.worker import Job, StepFunction

STEP_ORDER = (CONCEPT, *CONCEPT_STEPS)


class NotConnected:
    """Stands for a tool that the app cannot use yet."""

    def __init__(self, name: str):
        self._name = name

    def __getattr__(self, action: str) -> Any:
        raise NotImplementedError(f"{self._name} is not connected yet")


def real_modules(data: Path) -> Modules:
    return Modules(
        claude=ClaudeCode(minutes=30),  # searching and reading many pages takes time
        voice=ChosenVoice(data),
        engine=Blender(data),
        youtube=NotConnected("YouTube"),
        pages=WebPages(),
        texts=Remotion(data),
        music=(AceStep(data), Composer(data)),  # the second one is the backup
    )


def folders_of(job: Job) -> Folders:
    return Folders(job.folder.parents[3])  # the attempt is in videos/<video>/<step>/<number>


def look_function(concepts: Mapping[str, Concept]) -> StepFunction:
    """Makes new looks for the universe of a concept, over the scenes of one of its videos."""

    def make(job: Job) -> Any:
        concept = concepts.get(job.project.concept)
        if concept is None or concept.universe is None:
            raise LookupError(f"The universe of {job.project.concept} is missing or has a mistake")
        change = job.input.get("change") or {}
        if change.get("move") or change.get("stage") == MOVES:
            return find_ways(job, concept)
        return improve_look(job, concept)

    return make


def real_functions(concepts: MutableMapping[str, Concept]) -> dict[str, StepFunction]:
    """`concepts` is shared with the dashboard. It changes when a concept gets its universe, and
    when there is a new one. Both are saved beside the videos.
    """

    def concept_of(job: Job) -> Concept:
        concept = concepts.get(job.project.concept)
        universes = folders_of(job).universes
        proposed = job.results.get(CONCEPT)
        if concept is None and proposed:  # approved, like the results of all earlier steps
            place = concept_step.install(proposed, folders_of(job).concepts)
            concept = concepts[place.name] = load_concept(place, universes)
        if concept is None:
            raise LookupError(f"The concept {job.project.concept} is missing or has a mistake")
        # The results of earlier steps are approved, so this universe is too.
        approved = job.results.get(universe_step.STEP)
        if approved and concept.universe is None:
            universe_step.install(approved, concept, universes)
            concept = concepts[concept.id] = load_concept(concept.folder, universes)
        plan = job.results.get("shot_list")
        if job.step == "shot_list" and job.history:
            plan = job.history[-1]  # planned again, but in the same style
        mine = concept.for_plan(plan) if plan else concept
        shows_pictures = STEP_ORDER.index(job.step) >= STEP_ORDER.index("shot_list")
        # Only for a video in the current style. An older one follows its own style guide.
        if mine is concept and shows_pictures and style_rules.match(job, concept):
            for other in [*concepts.values()]:  # several concepts can share a universe
                if other.universe and other.universe.id == concept.universe.id:
                    concepts[other.id] = load_concept(other.folder, universes)
            mine = concepts[concept.id]
        return mine

    def market_study(job: Job) -> Any:
        if CONCEPT in job.results:
            concept_of(job)  # the list of concepts shows it from now on
        return use_theme(job)

    def final_approval(job: Job) -> Any:
        concept = concept_of(job)
        shown = ask_final_approval(job, concept) | {"kept": part_work.keep(job, concept)}
        # The preview may have moved the texts away from the faces.
        made = job.results.get("texts") or {}
        texts = (job.results.get("preview") or {}).get("texts") or made
        kept = {name: made.get(name) for name in ("trial", "reusable")}
        return shown | {"design": texts.get("design")} | kept

    def propose_concept(job: Job) -> Any:
        places = folders_of(job)
        return concept_step.propose_concept(job, places.concepts, places.universes)

    return {
        CONCEPT: propose_concept,
        "market_study": market_study,
        "universe": lambda job: universe_step.propose_universe(job, concept_of(job)),
        "idea": lambda job: find_stories(job, concept_of(job)),
        "fact_check": lambda job: check_facts(job, concept_of(job)),
        "script": lambda job: write_script(job, concept_of(job)),
        "voice": lambda job: narrate(job, concept_of(job), PRONUNCIATIONS),
        "shot_list": lambda job: plan_shots(job, concept_of(job)),
        "storyboard": lambda job: draw_storyboard(job, concept_of(job)),
        "texts": lambda job: design_texts(job, concept_of(job)),
        "soundtrack": lambda job: make_soundtrack(job, concept_of(job)),
        "preview": lambda job: make_preview(job, concept_of(job)),
        "render": lambda job: render_video(job, concept_of(job)),
        "edit": lambda job: edit_video(job, concept_of(job)),
        "details": lambda job: write_details(job, concept_of(job)),
        "final_approval": final_approval,
    }


def check_skills() -> None:
    """Every page that a step needs must be there. Raises SkillError if one is missing."""
    motion.SKILL.pages([*motion.FOR_SHOTS, *motion.FOR_REVIEW, *motion.FOR_ARTIST])
    motion.SKILL.pages(motion.FOR_RHYTHM)
    pages = (storytelling.FOR_CONCEPT, storytelling.FOR_IDEAS, storytelling.FOR_SCRIPT)
    pages += (storytelling.FOR_EDITOR, storytelling.FOR_SHOTS, storytelling.FOR_DETAILS)
    storytelling.SKILL.pages([name for names in pages for name in names])
    art_direction.check_scorecard()
    universe_tool.SKILL.pages(universe_step.PAGES)
    casting.skill_rules()
    MUSIC.path(SCRIPT)
    publish_kit.SKILL.path(publish_kit.SCRIPT)
    for name in (*universe_step.FILES, universe_tool.SCRIPT):
        universe_tool.SKILL.path(name)


def update_skills() -> bool:
    """Gets the latest skills and tells the owner. Without any, the steps that need them stop."""
    try:
        print(skills.refresh(check_skills))
    except skills.SkillError as error:
        print(f"Skills: missing, so Claude's steps cannot run. {error}")
        return False
    return True
