"""The pages of the screenwriting skill that the app sends to Claude."""

from shorts_studio import skills, storytelling


def test_every_page_of_the_skill_is_there() -> None:
    assert (storytelling.SKILL / "SKILL.md").is_file()
    guides = (
        storytelling.FOR_IDEAS,
        storytelling.FOR_SCRIPT,
        storytelling.FOR_EDITOR,
        storytelling.FOR_SHOTS,
    )
    for name in {name for guide in guides for name in guide}:
        assert len(skills.pages(storytelling.SKILL, [name])) > 1000


def test_history_is_never_made_gentler() -> None:
    # The skill refuses violence even as backstory. For real events, that would be false.
    guides = (storytelling.for_ideas, storytelling.for_script)
    guides += (storytelling.for_editor, storytelling.for_shots)
    for guide in guides:
        text = guide()
        assert text.index("that would be false history") < text.index("\n# ")
