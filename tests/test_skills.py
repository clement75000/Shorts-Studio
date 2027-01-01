"""The subscription to the owner's skills. A folder on this computer stands for GitHub."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import write_skills

from shorts_studio import (
    art_direction,
    cli,
    composer,
    folders,
    motion,
    publish_kit,
    skills,
    storytelling,
    universe_tool,
)
from shorts_studio.paths import SKILLS
from shorts_studio.real_steps import check_skills, update_skills
from shorts_studio.skills import SkillError, refresh

SCORECARD = "plugins/media/skills/art-director/references/scorecard.md"


class GitHub:
    def __init__(self, folder: Path):
        self.folder, self.address = folder, str(folder)
        write_skills(folder)
        self.git("init", "--quiet")
        self.save()

    def git(self, *arguments: str) -> None:
        who = ("-c", "user.name=Test", "-c", "user.email=test@example.org")
        program = shutil.which("git")
        subprocess.run([program, *who, *arguments], cwd=self.folder, check=True)  # noqa: S603

    def save(self) -> None:
        self.git("add", "--all")
        self.git("commit", "--quiet", "--message", "Change")

    def write(self, page: str, text: str) -> None:
        (self.folder / page).write_text(text, encoding="utf-8")
        self.save()


@pytest.fixture
def github(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> GitHub:
    monkeypatch.setattr(skills, "HOME", tmp_path / "data" / "skills" / "claude-skills")
    return GitHub(tmp_path / "github")


def test_the_project_subscribes_and_keeps_no_copy() -> None:
    settings = json.loads(skills.SUBSCRIPTION.read_text(encoding="utf-8"))
    owners = (art_direction.SKILL, composer.SKILL, motion.SKILL, storytelling.SKILL)
    for skill in (*owners, universe_tool.SKILL):
        assert settings["enabledPlugins"][f"{skill.plugin}@{skills.MARKETPLACE}"] is True
        assert not (SKILLS / skill.name).exists()
    assert skills._address() == "https://github.com/clement75000/Claude-Skills.git"


def test_the_first_start_downloads_the_skills(github: GitHub) -> None:
    with pytest.raises(SkillError, match="Connect to the internet"):
        motion.SKILL.page("cinematography")
    assert "up to date" in refresh(check_skills, github.address)
    assert "# Page cinematography" in motion.SKILL.page("cinematography")


def test_the_next_start_gets_the_changes(github: GitHub) -> None:
    refresh(check_skills, github.address)
    page = "plugins/motion/skills/motion-video-design/references/cinematography.md"
    github.write(page, "# Better")
    assert "up to date" in refresh(check_skills, github.address)
    assert motion.SKILL.page("cinematography") == "# Better"


def test_without_internet_the_last_version_is_used(github: GitHub, tmp_path: Path) -> None:
    refresh(check_skills, github.address)
    assert "not updated" in refresh(check_skills, str(tmp_path / "nothing"))
    assert "# Page" in motion.SKILL.page("cinematography")


@pytest.mark.parametrize(
    ("text", "said"),
    [("- **beauty**: nice.", "other scores"), (None, "pass mark")],
)
def test_a_version_that_the_app_cannot_use_is_left_out(github: GitHub, text, said) -> None:
    refresh(check_skills, github.address)
    before = (skills.HOME / SCORECARD).read_text(encoding="utf-8")
    github.write(SCORECARD, text or before.replace("under 4", "under 3"))
    message = refresh(check_skills, github.address)
    assert "not updated" in message
    assert said in message
    check_skills()


def test_a_page_that_is_gone_is_left_out(github: GitHub) -> None:
    refresh(check_skills, github.address)
    (github.folder / SCORECARD).unlink()
    github.save()
    assert "not updated" in refresh(check_skills, github.address)
    check_skills()


def test_a_cut_download_is_not_used(github: GitHub, tmp_path: Path) -> None:
    with pytest.raises(SkillError, match="Git said"):
        refresh(check_skills, str(tmp_path / "nothing"))
    assert not skills.HOME.exists()
    assert "up to date" in refresh(check_skills, github.address)


@pytest.mark.parametrize("repository", ["--upload-pack=x", "a/b/c", "https://example.org/a", 3])
def test_only_a_github_repository_is_accepted(tmp_path, monkeypatch, repository) -> None:
    known = {"claude-skills": {"source": {"repo": repository}}}
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"extraKnownMarketplaces": known}), encoding="utf-8")
    monkeypatch.setattr(skills, "SUBSCRIPTION", path)
    with pytest.raises(SkillError, match="GitHub repository"):
        skills._address()


def test_the_owner_is_told(github: GitHub, tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(skills, "_address", lambda: github.address)
    assert update_skills()
    assert "Skills: up to date" in capsys.readouterr().out
    monkeypatch.setattr(skills, "HOME", tmp_path / "other" / "claude-skills")
    monkeypatch.setattr(skills, "_address", lambda: str(github.folder / "nothing"))
    assert not update_skills()
    assert "Skills: missing" in capsys.readouterr().out


def test_the_command_says_if_it_worked(tmp_path: Path, monkeypatch) -> None:
    folders.save(folders.Choice(str(tmp_path)))
    for worked in (True, False):
        monkeypatch.setattr(cli, "update_skills", lambda worked=worked: worked)
        monkeypatch.setattr(universe_tool, "check_skill", lambda: None)
        monkeypatch.setattr(publish_kit, "check_skill", lambda: None)
        assert cli.main(["skills"]) == (0 if worked else 1)
    with cli.only_worker(tmp_path):
        assert cli.main(["skills"]) == 1


def test_a_universe_skill_that_does_not_work_is_explained(tmp_path, monkeypatch, capsys) -> None:
    def fail():
        raise universe_tool.ToolError("The script is broken")

    folders.save(folders.Choice(str(tmp_path)))
    monkeypatch.setattr(cli, "update_skills", lambda: True)
    monkeypatch.setattr(universe_tool, "check_skill", fail)
    assert cli.main(["skills"]) == 1
    assert "The script is broken" in capsys.readouterr().out
