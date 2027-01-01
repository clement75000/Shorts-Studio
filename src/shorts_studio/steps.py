"""The steps that the pipeline knows, in the order of section 3 of the technical plan."""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


class Approval(StrEnum):
    """When the owner's approval is needed."""

    NONE = "none"
    AFTER = "after"  # the owner approves the result
    BEFORE = "before"  # the owner confirms before the step may start


@dataclass(frozen=True)
class Step:
    name: str
    approval: Approval = Approval.NONE
    goes_on: bool = False  # after an interruption, it starts again by itself where it stopped


PUBLISH = "publish"
CONCEPT = "concept"

STEPS = (
    Step(CONCEPT, Approval.AFTER),  # only to create a new concept
    Step("market_study"),
    Step("universe", Approval.AFTER),  # only until the concept has one
    Step("idea", Approval.AFTER),
    Step("fact_check"),
    Step("script", Approval.AFTER),
    Step("voice"),
    Step("shot_list"),
    Step("storyboard", Approval.AFTER, goes_on=True),
    Step("texts", goes_on=True),
    Step("soundtrack", goes_on=True),
    Step("preview", Approval.AFTER, goes_on=True),
    Step("render", goes_on=True),
    Step("edit", goes_on=True),
    Step("details"),
    Step("final_approval", Approval.AFTER),
    Step(PUBLISH, Approval.BEFORE),
    Step("analytics"),
)
# The steps that a concept can choose from: it exists already.
CONCEPT_STEPS = tuple(step.name for step in STEPS if step.name != CONCEPT)
STEP_BY_NAME = {step.name: step for step in STEPS}

# What can be done again when the owner refuses a result. The first one is the usual choice. A
# step that is not here is done again itself.
REDONE_BY = {
    "storyboard": ("shot_list", "voice"),
    "preview": ("shot_list", "preview", "texts", "soundtrack", "voice"),
    "final_approval": ("details",),
}


# Work that lies over the pictures. A note for it must never start the 3D work again.
OVER_THE_PICTURES = ("texts", "soundtrack")
# Notes that are only for the step that the owner chose.
ONLY_THERE = (*OVER_THE_PICTURES, "voice")


def attempt_folder(video: Path, step: str, number: int) -> Path:
    """Where an attempt keeps its files. The folder `publish` of a video is for what gets posted,
    and has the same name in the owner's other apps."""
    return video / ("upload" if step == PUBLISH else step) / str(number)


def check_steps(names: Sequence[str]) -> None:
    """Refuses unknown, repeated or reordered steps, and publishing without final approval."""
    unknown = [name for name in names if name not in STEP_BY_NAME]
    if unknown:
        raise ValueError(f"Unknown steps: {', '.join(unknown)}")
    if not names:
        raise ValueError("A video needs at least one step")
    if list(names) != [step.name for step in STEPS if step.name in names]:
        raise ValueError("Steps must follow the pipeline's order, each at most once")
    if PUBLISH in names and "final_approval" not in names:
        raise ValueError("A video cannot be published without the final approval")
