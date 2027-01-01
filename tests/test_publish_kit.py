"""The files to post, which the owner's three apps share. The skill's script is a pretend one."""

import json
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest
from library import CONCEPTS, NO_UNIVERSES
from starlette.testclient import TestClient

from shorts_studio import publish_kit
from shorts_studio.concepts import load_concept
from shorts_studio.dashboard.app import create_app
from shorts_studio.database import open_database
from shorts_studio.publish_kit import KitError, folder_of, make, make_missing, mark_posted, read
from shorts_studio.steps import attempt_folder
from shorts_studio.store import Store

CONCEPT = load_concept(CONCEPTS / "last_60_seconds", NO_UNIVERSES)
NAME = "short-the-last-cafe-of-pompeii"
ADDRESS = "127.0.0.1:8420"
OTHER = {"youtube-else": {"youtube": {"at": "2026-12-01T10:00:00+01:00", "of": "main"}}}


class Studio:
    def __init__(self, connection, data: Path, video: Path):
        self.store, self.data = Store(connection), data
        self.finished = data / "finished.mp4"
        self.finished.write_bytes(video.read_bytes())
        steps = ["fact_check", "final_approval", "publish"]
        self.id = self.store.create_project(CONCEPT.id, "The Last Café of Pompeii", steps)
        self.store.finish(self.store.start(self.id, "fact_check"), {})
        self.show()

    @property
    def folder(self) -> Path:
        return folder_of(self.data, self.id)

    @property
    def project(self):
        return self.store.project(self.id)

    def approved(self, **more) -> dict:
        details = {
            "title": "Pompeii’s last minute",
            "description": "The narration uses a synthetic voice.\n\n#history #pompeii",
            "altered": {"answer": True},
            "for_children": {"answer": False},
            "ai_music": True,
        }
        return {"video": str(self.finished), "details": details | more, "credits": ["By A"]}

    def show(self, **more) -> int:
        attempt = self.store.start(self.id, "final_approval")
        self.store.finish(attempt, self.approved(**more))
        return attempt

    def make(self, **more) -> dict:
        make(self.folder, self.project, self.approved(**more), True)
        return self.saved(f"{NAME}.json")

    def saved(self, name: str) -> dict:
        return json.loads((self.folder / name).read_text("utf-8"))

    def save(self, name: str, data) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        text = data if isinstance(data, str) else json.dumps(data)
        (self.folder / name).write_text(text, "utf-8")

    def another_cut(self) -> None:
        # A box that players skip, so the file differs and still plays.
        with self.finished.open("ab") as file:
            file.write(b"\x00\x00\x00\x08free")


@pytest.fixture
def studio(tmp_path: Path, small_video: Path) -> Iterator[Studio]:
    with closing(open_database(tmp_path / "studio.db")) as connection:
        yield Studio(connection, tmp_path, small_video)


def test_everything_to_post_is_in_one_folder(studio: Studio) -> None:
    made = studio.make()
    assert made["id"] == NAME
    assert made["source"] == {"app": "shorts-studio", "project": str(studio.id)}
    assert (made["video"]["width"], made["video"]["height"]) == (108, 192)
    assert 0 < made["video"]["seconds"] < 1
    assert made["youtube"]["isAiGeneratedContent"] is True
    assert made["youtube"]["madeForKids"] is False
    assert made["youtube"]["category"] == "EDUCATION"
    assert made["rights"] == {"platforms": ["youtube"], "credits": ["By A"]}
    assert "AI music" in made["notes"]
    files = {p.relative_to(studio.folder).as_posix() for p in studio.folder.rglob("*")}
    folders = {"videos", "miniatures", "screenshots"}
    assert files == folders | {f"videos/{NAME}.mp4", f"{NAME}.json", f"{NAME}.md", "README.md"}
    copy = studio.folder / made["video"]["file"]
    assert copy.read_bytes() == studio.finished.read_bytes()
    assert not copy.samefile(studio.finished)
    assert f"`{NAME}.md`" in (studio.folder / "README.md").read_text("utf-8")


def test_approved_again_keeps_its_name(studio: Studio) -> None:
    first = studio.make()
    studio.save(f"{NAME}.json", first | {"tiktok": {"caption": "Ours"}, "later": 1})
    words = studio.make(title="Another title")
    assert words["youtube"]["title"] == "Another title"
    assert (words["id"], words["tiktok"], words["later"]) == (NAME, {"caption": "Ours"}, 1)
    assert "Another title" in (studio.folder / f"{NAME}.md").read_text("utf-8")
    studio.another_cut()
    again = studio.make()
    assert "tiktok" not in again  # it was about another video
    assert again["video"]["sha256"] != first["video"]["sha256"]
    assert len([*studio.folder.glob("*.json")]) == 1


def test_a_text_written_by_hand_is_never_replaced(studio: Studio) -> None:
    studio.save(f"{NAME}.md", "Mine")
    studio.make()
    assert (studio.folder / f"{NAME}.md").read_text("utf-8") == "Mine"


def test_a_mistake_changes_nothing(studio: Studio) -> None:
    with pytest.raises(KitError, match="a mistake"):
        studio.make(title="BAD")
    assert not studio.folder.exists()


def test_a_newer_file_is_never_replaced(studio: Studio) -> None:
    newer = studio.make() | {"schema": "publish/2"}
    studio.save(f"{NAME}.json", newer)
    with pytest.raises(KitError, match="not in the format"):
        studio.make()
    assert studio.saved(f"{NAME}.json") == newer
    assert read(studio.folder, studio.project) is None


def test_a_title_without_latin_letters_has_a_name(studio: Studio) -> None:
    video = studio.store.create_project(CONCEPT.id, "最後の一分", ["edit"])
    path = make(folder_of(studio.data, video), studio.store.project(video), studio.approved(), True)
    assert path.stem == f"short-{video}"


def test_what_is_posted_is_shared(studio: Studio) -> None:
    studio.make()
    studio.save("posted.json", {"schema": "posted/1", "posted": OTHER, "later": 1})
    mark_posted(studio.folder, studio.project, "youtube.com/shorts/x")
    saved = studio.saved("posted.json")
    assert (saved["later"], saved["posted"]["youtube-else"]) == (1, OTHER["youtube-else"])
    mark = saved["posted"][NAME]["youtube"]
    assert mark["url"] == "https://youtube.com/shorts/x"
    assert mark["at"].endswith("Z")
    kit = read(studio.folder, studio.project)
    assert kit.posted.is_this_one
    studio.another_cut()
    studio.make()
    assert not read(studio.folder, studio.project).posted.is_this_one
    publish_kit.unmark_posted(studio.folder, studio.project)
    assert studio.saved("posted.json")["posted"] == OTHER


def test_the_day_stays_when_only_the_link_changes(studio: Studio) -> None:
    studio.make()
    old = {"at": "2026-12-01T10:00:00Z", "of": "kept"}
    studio.save("posted.json", {"schema": "posted/1", "posted": {NAME: {"youtube": old}}})
    mark_posted(studio.folder, studio.project, "https://youtu.be/x")
    mark = studio.saved("posted.json")["posted"][NAME]["youtube"]
    assert (mark["at"], mark["of"], mark["url"]) == (old["at"], "kept", "https://youtu.be/x")


@pytest.mark.parametrize("link", ["javascript:alert(1)", "not a link", "file:///x"])
def test_only_web_addresses_are_saved(studio: Studio, link: str) -> None:
    studio.make()
    with pytest.raises(KitError, match="not a web address"):
        mark_posted(studio.folder, studio.project, link)


@pytest.mark.parametrize(
    "broken",
    [
        "{",
        "[]",
        '{"schema": "posted/2", "posted": {}}',
        '{"schema": "posted/1", "posted": {"a": 1}}',
    ],
)
def test_marks_that_cannot_be_read_stay(studio: Studio, broken: str) -> None:
    studio.make()
    studio.save("posted.json", broken)
    with pytest.raises(KitError, match="nothing in it was changed"):
        mark_posted(studio.folder, studio.project, "")
    assert (studio.folder / "posted.json").read_text("utf-8") == broken
    assert "cannot be read" in read(studio.folder, studio.project).problem


def test_videos_approved_before_get_their_files_once(studio: Studio) -> None:
    assert make_missing(studio.store, studio.data) == []
    assert not studio.folder.exists()  # still waits for the owner
    shown = studio.store.attempt_to_approve(studio.id, "final_approval").id
    studio.store.approve(studio.id, "final_approval", shown)
    studio.finished.rename(studio.data / "away.mp4")
    assert "are not ready" in make_missing(studio.store, studio.data)[0]
    (studio.data / "away.mp4").rename(studio.finished)
    assert make_missing(studio.store, studio.data) == []
    changed = studio.saved(f"{NAME}.json") | {"notes": "Mine"}
    studio.save(f"{NAME}.json", changed)
    assert make_missing(studio.store, studio.data) == []
    assert studio.saved(f"{NAME}.json") == changed


def test_attempts_to_publish_have_another_folder() -> None:
    assert attempt_folder(Path("7"), "publish", 1) == Path("7/upload/1")
    assert attempt_folder(Path("7"), "edit", 2) == Path("7/edit/2")


def test_the_page_notes_what_is_posted(studio: Studio) -> None:
    app = create_app(studio.data / "studio.db", ADDRESS, {CONCEPT.id: CONCEPT}, lambda: True)
    with TestClient(app, base_url=f"http://{ADDRESS}") as browser:
        page = browser.get(f"/videos/{studio.id}").text
        token = page.split('name="form_token" value="')[1].split('"')[0]

        def send(place: str, status: int = 200, **form) -> str:
            answer = browser.post(
                f"/videos/{studio.id}/{place}",
                data={"form_token": token, **form},
                headers={"Origin": f"http://{ADDRESS}"},
            )
            assert answer.status_code == status
            return answer.text

        assert "Ready to post" not in page
        assert "Approve this video first" in send("kit/posted", 409)
        shown = studio.store.attempt_to_approve(studio.id, "final_approval").id
        assert "Ready to post" in send("final_approval/approve", attempt=shown)
        video = browser.get(f"/videos/{studio.id}/kit/video")
        assert video.content == studio.finished.read_bytes()
        assert f"{NAME}.mp4" in video.headers["content-disposition"]
        assert "not a web address" in send("kit/posted", 409, link="nothing")
        after = send("kit/posted", link="https://youtu.be/x")
        assert "Posted on YouTube" in after
        assert 'href="https://youtu.be/x"' in after
        # Posted by hand, so the app must never upload it a second time.
        assert "already posted" in send("publish/approve", 409, attempt=shown)
        assert "Ready to post" in send("kit/posted", undo="true")
        send("publish/approve", attempt=shown)


def test_an_approval_waits_until_the_files_are_saved(studio: Studio) -> None:
    studio.finished.unlink()
    app = create_app(studio.data / "studio.db", ADDRESS, {CONCEPT.id: CONCEPT}, lambda: True)
    with TestClient(app, base_url=f"http://{ADDRESS}") as browser:
        page = browser.get(f"/videos/{studio.id}").text
        token = page.split('name="form_token" value="')[1].split('"')[0]
        shown = studio.store.attempt_to_approve(studio.id, "final_approval").id
        answer = browser.post(
            f"/videos/{studio.id}/final_approval/approve",
            data={"form_token": token, "attempt": shown},
            headers={"Origin": f"http://{ADDRESS}"},
        )
    assert answer.status_code == 409
    assert studio.store.step(studio.id, "final_approval").state == "needs_approval"
