import wave
from pathlib import Path

import pytest

from shorts_studio.fakes import FakeClaude, FakeEngine3D, FakeVoice, FakeYouTube
from shorts_studio.modules import Shot


def test_fake_claude_gives_its_answers_in_order() -> None:
    claude = FakeClaude([{"a": 1}, RuntimeError("Limit reached")])
    assert claude.ask("First", {}) == {"a": 1}
    with pytest.raises(RuntimeError, match="Limit reached"):
        claude.ask("Second", {})
    with pytest.raises(RuntimeError, match="no answer left"):
        claude.ask("Third", {})
    assert claude.prompts == ["First", "Second", "Third"]


def test_fake_voice_makes_silence_as_long_as_its_words(tmp_path: Path) -> None:
    speech = FakeVoice().speak("One two three", tmp_path / "voice.wav")
    with wave.open(str(speech.audio)) as file:
        assert file.getnframes() / file.getframerate() == pytest.approx(speech.seconds)
    assert [word.text for word in speech.words] == ["One", "two", "three"]
    assert speech.words[-1].end == speech.seconds
    assert speech.is_draft


def test_fake_engine_only_renders_missing_frames(tmp_path: Path) -> None:
    engine, shot = FakeEngine3D(), Shot("street", 0.5, {})
    frames = engine.render(shot, tmp_path)
    assert len(frames) == engine.rendered == 12
    assert frames[0].read_bytes().startswith(b"\x89PNG")
    frames[3].unlink()
    assert engine.render(shot, tmp_path) == frames
    assert engine.rendered == 13


def test_fake_channel_finds_a_video_by_its_code(tmp_path: Path) -> None:
    video = tmp_path / "video.mp4"
    video.write_bytes(b"video")
    youtube = FakeYouTube()
    youtube_id = youtube.upload(video, "Title", "Text SS-1234")
    assert youtube.find("SS-1234") == youtube_id
    assert youtube.find("SS-9999") is None
