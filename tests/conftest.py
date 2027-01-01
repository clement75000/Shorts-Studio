"""Rules that apply to every test."""

import socket
from pathlib import Path

import keyring
import keyring.backend
import keyring.errors
import pytest

from shorts_studio import (
    art_direction,
    azure_voice,
    composer,
    folders,
    motion,
    music_model,
    publish_kit,
    skills,
    storytelling,
    ttsforfree,
    universe_step,
    universe_tool,
    voice_tools,
)
from shorts_studio.fakes import _plain_png
from shorts_studio.video import make_video


class MemoryKeyring(keyring.backend.KeyringBackend):
    """A pretend Windows Credential Manager."""

    priority = 1

    def __init__(self):
        super().__init__()
        self.keys = {}

    def get_password(self, service, username):
        return self.keys.get((service, username))

    def set_password(self, service, username, password):
        self.keys[service, username] = password

    def delete_password(self, service, username):
        if self.keys.pop((service, username), None) is None:
            raise keyring.errors.PasswordDeleteError


@pytest.fixture(autouse=True)
def protect_voices(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keeps tests away from the owner's real key and sign-in, and from the voice services.

    Azure's package does not use Python's sockets, so `block_internet` cannot stop it.
    """
    real = keyring.get_keyring()
    keyring.set_keyring(MemoryKeyring())

    def refuse(*_args):
        pytest.fail("A test tried to call Azure")

    def refuse_service(*_args):
        pytest.fail("A test tried to call TTSForFree")

    monkeypatch.setattr(azure_voice, "ask_azure", refuse)
    monkeypatch.setattr(azure_voice, "ask_voices", refuse)
    monkeypatch.setattr(ttsforfree, "ask_service", refuse_service)
    monkeypatch.setattr(voice_tools, "play", lambda _: None)  # tests stay silent
    yield
    keyring.set_keyring(real)


@pytest.fixture(autouse=True)
def protect_the_music_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test downloads it, or uses the graphics card."""

    def refuse(*_args, **_options):
        pytest.fail("A test tried to start or install ACE-Step")

    monkeypatch.setattr(music_model, "run_tied", refuse)
    monkeypatch.setattr(music_model, "_run", refuse)


PUBLISH_SCRIPT = """
export const madeFrom = (id) => `Made from ${id}.json`;
export const copyFile = (x) => `# ${x.youtube.title}\\n${madeFrom(x.id)}\\n`;
export const checkVideo = (x) => ({ faults: x.youtube.title.includes('BAD') ? ['a mistake'] : [] });
"""


def write_skills(home: Path) -> None:
    """Short pretend versions of the owner's skills. The real ones are never in this project."""
    pages = {
        motion.SKILL: {*motion.FOR_SHOTS, *motion.FOR_REVIEW, *motion.FOR_ARTIST},
        storytelling.SKILL: {
            *storytelling.FOR_IDEAS,
            *storytelling.FOR_SCRIPT,
            *storytelling.FOR_EDITOR,
            *storytelling.FOR_SHOTS,
            *storytelling.FOR_DETAILS,
        },
        art_direction.SKILL: {art_direction.SCORECARD},
        universe_tool.SKILL: {*universe_step.PAGES},
        composer.SKILL: set(),
        publish_kit.SKILL: set(),
    }
    for skill, names in pages.items():
        folder = home / "plugins" / skill.plugin / "skills" / skill.name
        (folder / "references").mkdir(parents=True)
        (folder / "SKILL.md").write_text(f"---\ndescription: {skill.name}\n---\n", "utf-8")
        for name in names:
            (folder / "references" / f"{name}.md").write_text(f"\n# Page {name}\n", "utf-8")
        if skill is universe_tool.SKILL:
            for name in (*universe_step.FILES, universe_tool.SCRIPT):
                (folder / name).parent.mkdir(exist_ok=True)
                (folder / name).write_text(f"Pretend {name}", "utf-8")
        if skill is composer.SKILL:
            (folder / "scripts").mkdir()
            (folder / composer.SCRIPT).write_text("raise SystemExit('Pretend')", "utf-8")
        if skill is publish_kit.SKILL:
            (folder / "scripts").mkdir()
            (folder / publish_kit.SCRIPT).write_text(PUBLISH_SCRIPT, "utf-8")
        if skill is art_direction.SKILL:
            scores = "".join(f"- **{name}**: good.\n" for name in art_direction.CRITERIA)
            fix = f"Each score under {art_direction.PASS_MARK} needs a fix."
            text = f"# Scorecard\n\n{scores}\n{fix}\n"
            (folder / "references" / "scorecard.md").write_text(text, "utf-8")


@pytest.fixture(scope="session")
def pretend_skills(tmp_path_factory: pytest.TempPathFactory) -> Path:
    home = tmp_path_factory.mktemp("skills") / "claude-skills"
    write_skills(home)
    return home


@pytest.fixture(autouse=True)
def use_pretend_skills(monkeypatch: pytest.MonkeyPatch, pretend_skills: Path) -> None:
    monkeypatch.setattr(skills, "HOME", pretend_skills)


@pytest.fixture(autouse=True)
def protect_the_owners_folder(monkeypatch: pytest.MonkeyPatch, tmp_path_factory) -> None:
    """Keeps tests away from the real videos: a move deletes files."""
    away = tmp_path_factory.mktemp("computer")
    monkeypatch.setattr(folders, "SETTINGS", away / "app" / "settings.json")
    monkeypatch.setattr(folders, "FIRST_CHOICE", away / "first" / "Shorts-Studio")
    monkeypatch.setattr(folders, "PROJECT", away / "project")
    (away / "project").mkdir()


@pytest.fixture(scope="session")
def small_video(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A real video of a quarter of a second."""
    folder = tmp_path_factory.mktemp("video")
    picture = folder / "frame.png"
    picture.write_bytes(_plain_png(108, 192, b"\xb0\x20\x18"))
    make_video([picture] * 6, None, None, folder / "video.mp4")
    return folder / "video.mp4"


LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}


@pytest.fixture(autouse=True)
def block_internet(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail any test that tries to reach the internet from Python.

    Tests must use the fake modules, never Claude, a voice service or YouTube.
    This does not cover other programs that a test starts, such as `claude`.
    """
    real_connect = socket.socket.connect
    real_getaddrinfo = socket.getaddrinfo

    def check(host: object) -> None:
        if isinstance(host, bytes):
            host = host.decode()
        if host is not None and host not in LOCAL_HOSTS:
            pytest.fail(f"A test tried to reach the internet: {host}")

    def connect(self: socket.socket, address):
        if self.family in (socket.AF_INET, socket.AF_INET6):
            check(address[0])
        return real_connect(self, address)

    def getaddrinfo(host, *args, **kwargs):
        check(host)
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
