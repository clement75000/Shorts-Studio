"""The steps that are really built, with the real tools."""

from collections.abc import Mapping
from typing import Any

from shorts_studio.claude_code import ClaudeCode
from shorts_studio.concepts import Concept
from shorts_studio.modules import Modules
from shorts_studio.stories import find_stories, use_theme
from shorts_studio.worker import Job, StepFunction


class NotConnected:
    """Stands for a tool that the app cannot use yet."""

    def __init__(self, name: str):
        self._name = name

    def __getattr__(self, action: str) -> Any:
        raise NotImplementedError(f"{self._name} is not connected yet")


def real_modules() -> Modules:
    return Modules(
        claude=ClaudeCode(),
        voice=NotConnected("The voice"),
        engine=NotConnected("Blender"),
        youtube=NotConnected("YouTube"),
    )


def real_functions(concepts: Mapping[str, Concept]) -> dict[str, StepFunction]:
    def idea(job: Job) -> Any:
        concept = concepts.get(job.project.concept)
        if concept is None:
            raise LookupError(f"The concept {job.project.concept} is missing or has a mistake")
        return find_stories(job, concept)

    return {"market_study": use_theme, "idea": idea}
