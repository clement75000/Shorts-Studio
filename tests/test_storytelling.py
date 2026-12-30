"""How the pages of the screenwriting skill are presented to Claude."""

from shorts_studio import storytelling


def test_history_is_never_made_gentler() -> None:
    # The skill refuses violence even as backstory. For real events, that would be false.
    guides = (storytelling.for_ideas, storytelling.for_script)
    guides += (storytelling.for_editor, storytelling.for_shots)
    for guide in guides:
        text = guide()
        assert text.index("that would be false history") < text.index("\n# ")
