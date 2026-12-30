"""Reads pages of the skills copied in `.claude/skills`, for prompts that cannot open files."""

from collections.abc import Sequence
from pathlib import Path


def pages(skill: Path, names: Sequence[str]) -> str:
    return "\n".join(
        (skill / "references" / f"{name}.md").read_text(encoding="utf-8") for name in names
    )
