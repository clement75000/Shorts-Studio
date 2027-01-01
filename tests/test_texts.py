"""The texts of a video. Claude, the art director, Blender and Remotion are always fake."""

import json
import re
from contextlib import closing
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from test_scene_work import Engine
from theatre import CONCEPT

from shorts_studio import series, skill_log, texts
from shorts_studio.art_direction import PASS_MARK
from shorts_studio.dashboard.app import create_app
from shorts_studio.database import open_database
from shorts_studio.fakes import FakeClaude, _plain_png, fake_modules
from shorts_studio.modules import Modules, Paused, PlanLimit, TextsError
from shorts_studio.paths import REMOTION
from shorts_studio.real_steps import real_functions
from shorts_studio.skills import Skill
from shorts_studio.store import Store
from shorts_studio.worker import Worker

ADDRESS = "127.0.0.1:8420"
STEPS = ["script", "voice", "shot_list", "storyboard", "texts", "preview", "final_approval"]
CAMERA = {"framing": "wide", "height": "eye", "move": "still", "target": "center"}
SHOT = {"seconds": 1.0, "frames": 24, "what": "A hall", "said": "", "cast": []}
SHOT |= {"place": "room", "light": "daylight", "camera": CAMERA}
SHOTS = [SHOT | {"name": f"shot-{n:02}", "start": n - 1.0} for n in (1, 2)]
PLAN = {"seconds": 2.0, "frames": 48, "cast": [], "missing": [], "shots": SHOTS}
LINE = {"id": "line-1", "text": "The hall is quiet", "start": 0.0, "end": 2.0}
WORDS = [
    {"line": "line-1", "text": word, "start": i / 2, "end": (i + 1) / 2}
    for i, word in enumerate(LINE["text"].split())
]


def design(code: str) -> dict:
    return {"code": code, "summary": f"Made {code}."}


def judged(score: int, *lessons: str) -> dict:
    fix = {"shot": "shot-02", "criterion": "look", "problem": "It is dull", "fix": "Use gold"}
    return {
        "scores": dict.fromkeys(texts.SCORES, score),
        "fixes": [] if score >= PASS_MARK else [fix],
        "for_shot_list": "",
        "lessons": list(lessons),
    }


class Claude(FakeClaude):
    """Designs with one list of answers, and judges in another conversation with the other."""

    def __init__(self, designs=(), looks=()):
        super().__init__()
        self.designs, self.looks = list(designs), list(looks)
        self.asked: list[str] = []
        self.judged: list[str] = []

    chosen: dict | None = None  # the answer about the graphics

    def look(self, folder: Path, prompt: str, schema, on_open=None):
        if "graphics" in schema["properties"]:
            return self.chosen or {"graphics": []}
        if "code" in schema["properties"]:
            self.asked.append(prompt)
            on_open(r"F:\app\.claude\skills\remotion-captions\SKILL.md")
            answer = self.designs.pop(0)
        else:
            self.judged.append(prompt)
            for name in re.findall(r"^- \S+: (\S+\.png)$", prompt, re.MULTILINE):
                assert (folder / name).is_file()
            answer = self.looks.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class Artist(Claude):
    """Also does the 3D work."""

    built = 0

    def work(self, folder: Path, prompt: str, schema, on_open=None):
        self.built += 1
        (folder / "scene.py").write_text("good = 1", encoding="utf-8")
        return {"summary": "Built the hall"}


class Studio:
    def __init__(self, connection, folder: Path):
        self.folder, self.store = folder, Store(connection)
        self.engine, self.texts = Engine(), fake_modules().texts
        self.video = self.new_video()

    def new_video(self, steps=STEPS, facts: dict | None = None) -> int:
        self.video = video = self.store.create_project(CONCEPT.id, "Hall", steps)
        pictures = {}
        for number, shot in enumerate(SHOTS):
            path = self.folder / f"board-{number}.png"
            path.write_bytes(_plain_png(432, 768, bytes([90, 40 * number, 0])))
            pictures[shot["name"]] = str(path)
        if facts:
            self.finish("fact_check", facts)
        script = {"lines": [{"id": "line-1", "on_screen": ""}], "source_note": "From Tacitus"}
        self.finish("script", script)
        self.store.approve(video, "script", self.last("script").id)
        voice = self.folder / "voice.mp3"
        fake_modules().voice.speak(LINE["text"], voice)
        self.finish("voice", {"words": WORDS, "lines": [LINE], "seconds": 2.0, "audio": str(voice)})
        self.finish("shot_list", PLAN)
        self.finish("storyboard", {"pictures": pictures})
        self.store.approve(video, "storyboard", self.last("storyboard").id)
        return video

    def finish(self, step: str, output: dict) -> None:
        used = self.store.latest_results(self.video, before=step)
        used = {"uses_attempts": {name: attempt.id for name, attempt in used.items()}}
        self.store.finish(self.store.start(self.video, step, used), output)

    def last(self, step: str):
        return self.store.attempts(self.video, step)[-1]

    def run(self, claude, *steps: str):
        found = real_functions({CONCEPT.id: CONCEPT})
        modules = vars(fake_modules())
        modules |= {"claude": claude, "engine": self.engine, "texts": self.texts}
        functions = {name: found[name] for name in steps or ("texts",)}
        worker = Worker(self.store, functions, Modules(**modules), self.folder)
        while worker.run_next():
            pass
        return self.last((steps or ("texts",))[-1])


@pytest.fixture
def studio(tmp_path: Path):
    with closing(open_database(tmp_path / "studio.db")) as connection:
        yield Studio(connection, tmp_path)


@pytest.fixture
def browser(studio):
    app = create_app(studio.folder / "studio.db", ADDRESS, {CONCEPT.id: CONCEPT}, lambda: True)
    with TestClient(app, base_url=f"http://{ADDRESS}", follow_redirects=False) as client:
        yield client


def refuse(studio, browser, note: str, redo: str):
    page = f"/videos/{studio.video}"
    token = re.search(r'name="form_token" value="([^"]+)"', browser.get(page).text)[1]
    form = {"form_token": token, "attempt": studio.last("preview").id, "note": note, "redo": redo}
    headers = {"origin": f"http://{ADDRESS}"}
    return browser.post(f"{page}/preview/refuse", data=form, headers=headers)


def test_claude_designs_and_the_art_director_approves(studio) -> None:
    claude = Claude([design("one")], [judged(4)])
    done = studio.run(claude)
    assert done.error is None
    assert Path(done.output["design"]).read_text(encoding="utf-8") == "one\n"
    assert done.output["review"]["approved"]
    assert list(done.output["pictures"]) == ["shot-01", "shot-02", "strip"]
    [prompt] = claude.asked
    for part in ("From Tacitus", "storyboard/shot-02.png: pictures 24 to 47", "SMALLEST"):
        assert part in prompt
    log = skill_log.read(studio.folder / f"videos/{studio.video}/texts/1")
    assert [entry["task"] for entry in log] == ["texts", "texts_look"]
    assert log[0]["opened"] == ["remotion-captions"]


def test_the_allowed_imports_are_those_of_the_guard() -> None:
    guard = (REMOTION / "guard.mjs").read_text(encoding="utf-8")
    listed = guard.split("const IMPORTS = {")[1].split("};")[0]
    names = set(re.findall(r'"([\w@/-]+)"', listed)) - {"CSSProperties", "ReactNode", "FC"}
    assert len(names) > 20
    for name in names:
        assert re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", texts.PROMPT), name


def test_mistakes_go_back_to_claude(studio) -> None:
    studio.texts.mistakes = [["The caption is too small"]]
    claude = Claude([design("BAD: fetch"), design("two"), design("three")], [judged(5)])
    done = studio.run(claude)
    assert Path(done.output["design"]).read_text(encoding="utf-8") == "three\n"
    assert "fetch" in claude.asked[1]
    assert "The caption is too small" in claude.asked[2]
    assert "YOUR LAST DESIGN\ntwo" in claude.asked[2]


def test_without_a_good_design_the_app_uses_its_own(studio, browser) -> None:
    done = studio.run(Claude([design("BAD: fetch")] * texts.DRAFTS))
    assert done.error is None
    assert done.output["design"] is None
    assert "fetch" in done.output["problem"]
    page = browser.get(f"/videos/{studio.video}").text
    assert "Claude's design could not be used" in page
    preview = studio.run(FakeClaude(), "preview")
    assert studio.texts.drawn == [None]
    assert "fetch" in preview.output["texts_problem"]


def test_the_best_design_is_kept(studio) -> None:
    claude = Claude(
        [design("one"), design("two"), design("three")],
        [judged(2, "Use fewer colors"), judged(3), judged(1)],
    )
    done = studio.run(claude)
    assert Path(done.output["design"]).read_text(encoding="utf-8") == "two\n"
    assert "Use gold" in claude.asked[1]
    assert "Use gold" in claude.judged[1]
    assert done.output["lessons"] == ["Use fewer colors"]


def test_a_design_that_cannot_be_judged_is_still_used(studio) -> None:
    done = studio.run(Claude([design("one")], [RuntimeError("No answer")]))
    assert Path(done.output["design"]).is_file()
    assert "No answer" in done.output["problem"]


@pytest.mark.parametrize("stop", [PlanLimit("later"), Paused("closed")])
def test_a_pause_keeps_the_design(studio, stop) -> None:
    claude = Claude([design("one")], [stop, judged(5)])
    studio.run(claude)  # a pause that is over goes on at once
    studio.run(claude)
    assert studio.last("texts").output["review"]["approved"]
    assert len(claude.asked) == 1


def test_a_broken_tool_stops_the_step(studio, monkeypatch) -> None:
    def broken(*order):
        raise TextsError("Remotion is not installed")

    monkeypatch.setattr(studio.texts, "check", broken)
    done = studio.run(Claude([design("one")]))
    assert "Remotion is not installed" in done.error


def test_a_note_on_the_texts_never_restarts_the_3d_work(studio, browser) -> None:
    claude = Artist([design("one"), design("two")], [judged(5), judged(5)])
    first = studio.run(claude, "texts", "preview")
    assert first.error is None
    assert claude.built == 1
    assert refuse(studio, browser, "Bigger captions", "texts").status_code == 303
    second = studio.run(claude, "texts", "preview")
    assert second.error is None
    assert second.id != first.id
    assert claude.built == 1
    assert "Bigger captions" in claude.asked[1]
    assert "YOUR LAST DESIGN FOR THIS VIDEO" in claude.asked[1]
    assert [path.read_text(encoding="utf-8") for path in studio.texts.drawn] == ["one\n", "two\n"]
    assert refuse(studio, browser, "More dust", "preview").status_code == 303
    studio.run(claude, "texts", "preview")
    assert claude.built == 2


def date(figure: str) -> dict:
    item = {"name": "", "figure": figure, "fact": 1}
    graphic = {"kind": "date", "line": "line-1", "items": [item], "why": "It says when."}
    return {"graphics": [graphic | {"country": "", "latitude": 0, "longitude": 0}]}


def test_a_graphic_shows_with_the_fact_that_proves_it(studio, browser) -> None:
    claim = {"text": "It happened in AD 41", "label": "confirmed", "sources": []}
    studio.new_video(["fact_check", *STEPS], {"claims": [claim], "unopened": []})
    claude = Claude([design("one")] * 2, [judged(5)] * 2)  # the other video too
    claude.chosen = date("AD 41")
    made = studio.run(claude)
    assert made.error is None
    [graphic] = made.output["graphics"]
    assert (graphic["text"], graphic["claims"][0]["text"]) == ("AD 41", claim["text"])
    assert '"text": "AD 41"' in claude.asked[-1]
    page = browser.get(f"/videos/{studio.video}").text
    assert "Graphics and the facts that prove them" in page
    assert claim["text"] in page


def test_a_graphic_that_no_fact_proves_is_left_out(studio) -> None:
    claim = {"text": "It happened in AD 41", "label": "confirmed", "sources": []}
    studio.new_video(["fact_check", *STEPS], {"claims": [claim], "unopened": []})
    claude = Claude([design("one")] * 2, [judged(5)] * 2)  # the other video too
    claude.chosen = date("AD 42")
    made = studio.run(claude)
    assert made.error is None
    assert made.output["graphics"] == []
    assert "is not in the words of fact 1" in made.output["graphics_problem"]


def cover_a_face(studio, monkeypatch) -> None:
    """The 3D pictures of the preview note a face, as the real Blender does."""
    render = studio.engine.render

    def noting(shot, folder, percent=100):
        made = render(shot, folder, percent)
        line = {"frame": 1, "faces": {"nobody": [400, 700, 700, 1000]}, "things": {}}
        (made[0].parent / "places.jsonl").write_text(json.dumps(line), encoding="utf-8")
        return made

    monkeypatch.setattr(studio.engine, "render", noting)


def test_the_preview_moves_a_text_away_from_a_face(studio, browser, monkeypatch) -> None:
    cover_a_face(studio, monkeypatch)
    claude = Artist([design("one"), design("moved")], [judged(5)])
    studio.run(claude, "texts")
    studio.texts.mistakes = [["the caption covers the face of nobody"]]
    preview = studio.run(claude, "preview")
    assert preview.error is None
    assert "the caption covers the face of nobody" in claude.asked[1]
    fitted = preview.output["texts"]
    assert Path(fitted["design"]).read_text(encoding="utf-8") == "moved\n"
    assert json.loads(Path(fitted["data"]).read_text(encoding="utf-8"))["faces"]
    assert studio.texts.drawn == [Path(fitted["design"])]
    assert preview.output["texts_problem"] is None
    assert "Texts moved for the 3D pictures" in browser.get(f"/videos/{studio.video}").text


def test_a_text_that_stays_on_a_face_is_reported(studio, monkeypatch) -> None:
    cover_a_face(studio, monkeypatch)
    bad = ["the caption covers the face of nobody"]
    claude = Artist([design(name) for name in ("one", "two", "three", "four")], [judged(5)])
    first = studio.run(claude, "texts")
    studio.texts.mistakes = [bad] * (texts.DRAFTS + 1)
    preview = studio.run(claude, "preview")
    assert preview.output["texts"]["design"] == first.output["design"]
    assert bad[0] in preview.output["texts_problem"]


def test_the_next_video_starts_from_the_approved_design(studio) -> None:
    first = studio.run(Claude([design("golden")], [judged(5)]))
    series.keep(studio.folder, CONCEPT.id, studio.video, first.output)
    series.keep(studio.folder, CONCEPT.id, studio.video, {"design": None})  # the app's own texts
    studio.new_video()
    claude = Claude([design("new")], [judged(5)])
    studio.run(claude)
    assert "THE DESIGN OF THE LAST APPROVED VIDEO" in claude.asked[0]
    assert "golden" in claude.asked[0]


def test_lessons_wait_for_the_preview(studio) -> None:
    studio.run(Claude([design("one")], [judged(5, "Keep the note quiet")]), "texts")
    assert not studio.store.lessons()
    preview = studio.run(FakeClaude(), "preview")
    studio.store.approve(studio.video, "preview", preview.id)
    assert "Keep the note quiet" in str(studio.store.lessons())


def test_the_page_shows_the_texts(studio, browser) -> None:
    studio.run(Claude([design("one")], [judged(5)]))
    page = f"/videos/{studio.video}"
    assert f'src="{page}/texts/1/shot-01"' in browser.get(page).text
    assert browser.get(f"{page}/texts/1/shot-01").headers["content-type"] == "image/png"
    assert browser.get(f"{page}/texts/1/other").status_code == 404


def test_an_older_video_has_no_texts_to_change(studio, browser) -> None:
    studio.new_video([step for step in STEPS if step != "texts"])
    preview = studio.run(FakeClaude(), "preview")
    assert preview.error is None
    assert not studio.texts.drawn  # FFmpeg draws its captions, as before
    assert 'value="texts"' not in browser.get(f"/videos/{studio.video}").text
    assert refuse(studio, browser, "Bigger", "texts").status_code == 409


def test_each_shot_shows_the_moment_with_the_most_texts() -> None:
    data = {
        "frames": 48,
        "captions": [{"from": 0, "to": 10}, {"from": 24, "to": 48}],
        "extras": [{"from": 26, "to": 34}],
    }
    chosen = texts.moments(data, SHOTS)
    assert chosen["shot-01"] <= 10
    assert 26 < chosen["shot-02"] <= 34


def test_new_advice_during_a_pause_keeps_the_design(studio, monkeypatch) -> None:
    claude = Claude([design("one"), design("two")], [judged(2), PlanLimit("later"), judged(5)])
    studio.run(claude)
    studio.store.add_lesson(CONCEPT.id, "texts", "Learned during the pause")
    monkeypatch.setattr(Skill, "pages", lambda *_: "A newer page")
    done = studio.run(claude)
    assert len(claude.asked) == 2
    assert done.output["review"]["looks"] == 2
    assert "Learned during the pause" in claude.judged[-1]
