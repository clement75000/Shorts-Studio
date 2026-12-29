"""The steps that are really built, with the real tools."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from shorts_studio.blender_engine import Blender
from shorts_studio.claude_code import ClaudeCode
from shorts_studio.concepts import Concept
from shorts_studio.details import ask_final_approval, write_details
from shorts_studio.edit import edit_video
from shorts_studio.facts import check_facts
from shorts_studio.modules import Modules
from shorts_studio.narration import narrate
from shorts_studio.pages import WebPages
from shorts_studio.paths import PRONUNCIATIONS
from shorts_studio.preview import make_preview
from shorts_studio.render import render_video
from shorts_studio.script import write_script
from shorts_studio.shots import plan_shots
from shorts_studio.stories import find_stories, use_theme
from shorts_studio.voices import ChosenVoice
from shorts_studio.worker import Job, StepFunction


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
    )


def real_functions(concepts: Mapping[str, Concept]) -> dict[str, StepFunction]:
    def concept_of(job: Job) -> Concept:
        concept = concepts.get(job.project.concept)
        if concept is None:
            raise LookupError(f"The concept {job.project.concept} is missing or has a mistake")
        return concept

    return {
        "market_study": use_theme,
        "idea": lambda job: find_stories(job, concept_of(job)),
        "fact_check": lambda job: check_facts(job, concept_of(job)),
        "script": lambda job: write_script(job, concept_of(job)),
        "voice": lambda job: narrate(job, concept_of(job), PRONUNCIATIONS),
        "shot_list": lambda job: plan_shots(job, concept_of(job)),
        "preview": lambda job: make_preview(job, concept_of(job)),
        "render": lambda job: render_video(job, concept_of(job)),
        "edit": lambda job: edit_video(job, concept_of(job)),
        "details": lambda job: write_details(job, concept_of(job)),
        "final_approval": lambda job: ask_final_approval(job, concept_of(job)),
    }
