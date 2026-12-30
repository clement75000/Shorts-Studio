"""The strips that show a movement, and the pages of the motion skill."""

import struct
from pathlib import Path

import pytest

from shorts_studio import motion
from shorts_studio.fakes import _plain_png
from shorts_studio.video import VideoError


@pytest.mark.parametrize(
    ("frames", "found"),
    [(1, [1]), (3, [1, 2, 3]), (24, [1, 7, 13, 18, 24]), (25, [1, 7, 13, 19, 25])],
)
def test_moments_of_a_short_shot(frames: int, found: list[int]) -> None:
    assert motion.moments(frames) == found


@pytest.mark.parametrize("frames", range(24, 145, 7))
def test_moments_are_evenly_spread(frames: int) -> None:
    found = motion.moments(frames)
    gaps = {b - a for a, b in zip(found, found[1:], strict=False)}
    assert (found[0], found[-1]) == (1, frames)
    assert motion.FEWEST <= len(found) <= motion.MOST
    assert max(gaps) - min(gaps) <= 1  # so that a distance in the strip means speed


def test_a_strip_shows_every_moment(tmp_path: Path) -> None:
    pictures = [tmp_path / f"frame_{number}.png" for number in range(7)]
    for picture in pictures:
        picture.write_bytes(_plain_png(432, 768, b"\x40\x20\x10"))
    strip = motion.strip(pictures)
    size = struct.unpack(">II", strip.read_bytes()[16:24])
    assert size == (5 * 216 + 4 * 6, 2 * 384 + 6)


def test_a_broken_picture_is_explained(tmp_path: Path) -> None:
    (tmp_path / "frame.png").write_bytes(b"not a picture")
    with pytest.raises(VideoError, match="side by side"):
        motion.strip([tmp_path / "frame.png"])


def test_every_page_of_the_skill_is_there() -> None:
    assert (motion.SKILL / "SKILL.md").is_file()
    for name in {*motion.FOR_SHOTS, *motion.FOR_REVIEW}:
        assert len(motion.pages([name])) > 1000
