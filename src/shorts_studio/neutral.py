"""Finds words that tie what all videos share to one time, one country or one story.

The Roman parts of the first video once came back in a story about London. So neither the shared
3D kit nor the prompts and the style guide of a concept may hold such words.
"""

import re

OF_ONE_STORY = re.compile(
    r"\b(rom(e|an|ans)|togas?|tunics?|sandals?|palaces?|emperors?|caesar|claudius|laurel|egypt\w*"
    r"|greek|greece|medieval|castles?|knights?|victorian|london|big ben|paris|bbc|soldiers?"
    r"|ancient|(1[0-8]|19)[0-9]{2}s?)\b",
    re.IGNORECASE,
)
SIZE = re.compile(r"\b(width = 1080|height = 1920)\b")  # these numbers are not years


def words_of_one_story(text: str) -> list[str]:
    return [match[0] for match in OF_ONE_STORY.finditer(SIZE.sub("", text))]
