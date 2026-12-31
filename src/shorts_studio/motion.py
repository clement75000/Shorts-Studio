"""What the motion-video-design skill teaches: the camera, the cuts, and how things move.

The skill is the owner's own, see `skills.py`. The shot list and the art director get the
pages that they need, because they cannot look for them. The 3D artist opens the skill by itself.
"""

from collections.abc import Sequence
from pathlib import Path

from shorts_studio.modules import FRAMES_PER_SECOND
from shorts_studio.skills import Skill
from shorts_studio.video import make_strip

SKILL = Skill("motion", "motion-video-design")
FOR_SHOTS = ("cinematography", "video-editing")
FOR_REVIEW = ("cinematography", "animation-principles")
FOR_RHYTHM = ("video-editing",)
FOR_ARTIST = ("animation-principles", "timing-and-easing")
PICTURES_PER_SECOND = 3  # in a strip
FEWEST, MOST = 5, 13  # pictures in a strip


def for_shots() -> str:
    return (
        "HOW TO PLAN CAMERA AND CUTS\n"
        "This is general advice from a motion designer. The rules, the kit and the style guide win"
        " over it. In this video every join is a straight cut and the music is composed after the"
        " cuts, so leave out what is about other transitions, speed ramps and cutting on beats."
        " Decide why the camera moves before you choose how; most shots can be still. Vary the"
        " lengths of the shots.\n\n"
        f"{SKILL.pages(FOR_SHOTS)}"
    )


def for_rhythm() -> str:
    return (
        "HOW TO JUDGE THE RHYTHM\n"
        "Advice from a motion designer. The rules of this series win over it.\n\n"
        f"{SKILL.pages(FOR_RHYTHM)}"
    )


def for_artist() -> str:
    return (
        "HOW THINGS AND PEOPLE MOVE\n"
        "Advice from a motion designer. The rules above and the style guide win over it.\n\n"
        f"{SKILL.pages(FOR_ARTIST)}"
    )


def moments(frames: int) -> list[int]:
    """Pictures at equal distances in time, with the first and the last one."""
    wanted = min(MOST, max(FEWEST, round(frames / FRAMES_PER_SECOND * PICTURES_PER_SECOND)))
    count = min(frames, wanted)
    if count == 1:
        return [1]
    return [1 + round(i * (frames - 1) / (count - 1)) for i in range(count)]


def strip(pictures: Sequence[Path]) -> Path:
    """One picture that shows a movement: its moments side by side, in reading order."""
    made = pictures[0].with_name("strip.png")
    make_strip(pictures, made)
    return made
