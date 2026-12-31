"""The real concept with a small made-up kit, so the tests do not depend on the neutral one.

Its look is fixed here too, so that a new look of the real concept does not change the tests.
"""

from dataclasses import replace
from pathlib import Path

from library import CONCEPTS, NO_UNIVERSES

from shorts_studio.concepts import load_concept
from shorts_studio.kit import load_kit
from shorts_studio.paths import KITS

THEATRE = Path(__file__).with_name("theatre.toml")
CONCEPT = replace(
    load_concept(CONCEPTS / "last_60_seconds", NO_UNIVERSES),
    kit=load_kit(THEATRE, KITS / "neutral"),
    style="realistic",
)
