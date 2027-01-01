"""New looks for a universe: three proposals over real scenes, corrected, then ranked twice."""

import base64
import json
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from test_dashboard import ADDRESS, SITE, click
from test_scene_work import CONCEPT, PLAN
from test_styles import CODE, FELT
from test_universe import ROME, make_concept, write_universe
from test_universe_step import universe

from shorts_studio import look_moves, look_review, looks, styles
from shorts_studio.blender_engine import EngineError
from shorts_studio.concepts import load_concept
from shorts_studio.dashboard.app import create_app
from shorts_studio.dashboard.security import LARGEST_WITH_PICTURES
from shorts_studio.database import open_database
from shorts_studio.fakes import FakeClaude, FakeEngine3D, _plain_png, fake_modules
from shorts_studio.modules import Paused, PlanLimit
from shorts_studio.real_steps import look_function
from shorts_studio.store import NotAllowed, Store
from shorts_studio.worker import Worker, looks_folder

JPEG = b"\xff\xd8\xff\xe0 a pretend picture"
NAMES = {"close": "Warmer", "step": "Paper world", "surprise": "Night glow"}
IDEAS = [
    {
        "key": key,
        "name": name,
        "look": f"{name} light.",
        "brief": f"Make {name}.",
        "why": "Nicer.",
        "inspired_by": [1, 9],
    }
    for key, name in NAMES.items()
]


class Artist(FakeClaude):
    """Thinks of three looks, writes them, and judges them."""

    def __init__(self):
        super().__init__([{"directions": IDEAS}])
        self.orders, self.judged, self.described = [], [], []
        self.code = {}  # by look: what it writes in its sessions, one after the other
        self.faults = {}  # by look: what the first judge sees
        self.rankings = []  # for each comparison, the looks as the test wants them
        self.stops = []  # raised at the next sessions
        self.why = "{} is warmer."
        self.job = None
        self.web = [{"url": "https://toys.example/a", "title": "Paper toys", "learned": "Cut."}]
        self.searches = []

    def ask(self, prompt: str, schema, tools=()):
        if not tools:
            return super().ask(prompt, schema)
        self.searches.append((prompt, tools))
        if isinstance(self.web, Exception):
            raise self.web
        return {"pages": self.web}

    def work(self, folder: Path, prompt: str, schema, on_open=None):
        self.orders.append((folder.name, prompt))
        if self.stops and (stop := self.stops.pop(0)):
            raise stop
        codes = self.code.get(folder.name, [])
        (folder / styles.CODE).write_text(codes.pop(0) if codes else CODE, encoding="utf-8")
        settings = json.loads((folder / styles.SETTINGS).read_text(encoding="utf-8"))
        settings |= {"look": f"{settings['name']} at last.", "id": "stolen", "people": "realistic"}
        (folder / styles.SETTINGS).write_text(json.dumps(settings), encoding="utf-8")
        return {"summary": f"Made {folder.name}"}

    def look(self, folder: Path, prompt: str, schema, on_open=None):
        if "examples" in folder.parts:
            self.described.append((sorted(path.name for path in folder.iterdir()), prompt))
            return {"look": "Low blue light"}
        if folder.name == "web":
            files = schema["properties"]["pictures"]["items"]["properties"]["file"]["enum"]
            assert files == sorted(path.name for path in folder.iterdir())
            seen = {"useful": True, "learned": "Folded edges."}
            return {"pictures": [{"file": name} | seen for name in files]}
        self.judged.append(prompt)
        names = schema["properties"]["ranking"]["items"]["enum"]
        assert sorted(path.stem for path in folder.glob("*.png")) == names
        criteria = schema["properties"]["looks"]["items"]["properties"]["scores"]["properties"]
        judged = [
            {
                "look": name,
                "scores": dict.fromkeys(criteria, 4),
                "strong": "Clear.",
                "weak": "Flat.",
                "faults": self.faults.pop(name, []),
            }
            for name in names
        ]
        ranking = self.rankings.pop(0) if self.rankings else names
        return {"looks": judged, "ranking": ranking, "why": self.why.format(ranking[0])}


class Engine(FakeEngine3D):
    version, scripts = "5.2", Path("blender")

    def __init__(self):
        super().__init__()
        self.drawn = []

    def try_command(self, shot, plan: Path) -> list[str]:
        return ["blender.exe", "--saved-style", shot.scene["saved_style"]]

    def stills(self, shot, folder: Path, frames, percent: int, quick: bool = False):
        saved = shot.scene.get("saved_style")
        self.drawn.append((shot.name, frames, saved, shot.scene["code"]))
        if saved and "broken" in (Path(saved) / styles.CODE).read_text(encoding="utf-8"):
            raise EngineError("The saved style of the series, line 3: NameError")
        pictures = self.render(shot, folder / shot.name)  # FFmpeg needs even sizes
        return [pictures[number - 1] for number in frames]


class Studio:
    def __init__(self, connection, folder: Path):
        self.folder, self.harbor = folder, write_universe(folder / "universes" / "harbor")
        canon = universe("Harbor") | {"id": "harbor", "version": "1.0.0"}
        (self.harbor / "universe.json").write_text(json.dumps(canon), encoding="utf-8")
        self.source, self.concepts = make_concept(folder, ROME), {}
        self.load()
        [name] = self.concepts
        self.store, self.claude, self.engine = Store(connection), Artist(), Engine()
        self.modules = replace(fake_modules(), claude=self.claude, engine=self.engine)
        app = create_app(folder / "studio.db", ADDRESS, self.concepts, lambda: True)
        self.browser = TestClient(app, base_url=SITE)
        self.start_worker()
        self.video = self.store.create_project(name, "Hall", ["shot_list", "storyboard"])

    def load(self) -> None:
        concept = load_concept(self.source, self.folder / "universes")
        self.concepts[concept.id] = replace(concept, kit=CONCEPT.kit)  # that of the pretend plan

    def start_worker(self) -> None:
        self.worker = Worker(
            self.store, {}, self.modules, self.folder, looks=look_function(self.concepts)
        )

    def draw_storyboard(self) -> None:
        scene = self.folder / "rough.py"
        scene.write_text("# the scenes", encoding="utf-8")
        self.store.finish(self.store.start(self.video, "shot_list"), PLAN)
        board = {"plan": PLAN, "scene": str(scene)}
        self.store.finish(self.store.start(self.video, "storyboard"), board)

    def save_style(self) -> None:
        styles.save(self.harbor, FELT, CODE)
        self.load()

    def ask(self, **form):
        return click(self.browser, "/universes/harbor/looks", **form)

    @property
    def asked(self):
        return self.store.look_requests("harbor")[-1]

    @property
    def page(self) -> str:
        return self.browser.get("/universes").text


@pytest.fixture
def studio(tmp_path: Path):
    with closing(open_database(tmp_path / "studio.db")) as connection:
        made = Studio(connection, tmp_path)
        made.draw_storyboard()
        yield made


def test_claude_makes_three_looks_and_the_owner_compares_them(studio: Studio) -> None:
    assert "Improve the look" in studio.page
    assert studio.ask(wish=" Softer  light ").status_code < 400
    assert "Claude is making three new looks" in studio.page
    assert studio.worker.run_next()
    made = studio.asked.output
    assert {look["key"] for look in made["looks"]} == {"current", *NAMES}
    assert (made["shots"], made["stage"]) == (["shot-01"], looks.PICTURE)  # the widest one
    [ideas] = studio.claude.prompts
    assert "Softer light" in ideas and "Never go against the essential rules" in ideas
    assert [name for name, _ in studio.claude.orders] == [*NAMES]  # one session each is enough
    assert "Make Paper world." in studio.claude.orders[1][1]
    assert len(studio.claude.judged) == 1 + look_review.TIMES
    # Each look builds the same moment with its own copy of the video's code.
    drawn = {(name, *frames) for name, frames, _, _ in studio.engine.drawn}
    assert drawn == {("shot-01", PLAN["shots"][0]["frames"])}
    owners = [Path(code).parent.name for *_, code in studio.engine.drawn]
    assert owners == ["1", *NAMES]  # first the look of now, from the folder of the request
    page = studio.page
    assert "New looks, the best first" in page and "Your look now" in page
    assert "Develop this look" in page and "Use this look" not in page
    for look in made["looks"]:
        address = f"/universes/harbor/looks/1/{look['key']}/shot-01"
        assert address in page
        assert studio.browser.get(address).headers["content-type"] == "image/png"
    assert "Night glow at last." in page
    assert not studio.worker.run_next()  # nothing is made twice
    assert not styles.versions(studio.harbor)  # nothing changes without the owner


def test_the_app_decides_how_a_style_is_identified(studio: Studio) -> None:
    studio.save_style()
    studio.ask()
    studio.worker.run_next()
    folder = looks_folder(studio.folder, "harbor", 1)
    made = {key: styles.load_draft(folder / key) for key in NAMES}
    # An improved style keeps its 3D parts. Another style never gets them.
    assert [made[key].id for key in NAMES] == ["felt", "look-1-step", "look-1-surprise"]
    assert {style.people for style in made.values()} == {"stylized"}
    assert (folder / "step" / "example.py").read_text(encoding="utf-8") == CODE


def test_the_judge_never_learns_which_look_is_the_current_one(studio: Studio) -> None:
    studio.save_style()
    studio.ask()
    studio.worker.run_next()
    for prompt in studio.claude.judged:
        assert not any(name in prompt for name in ("Felt", "current", *NAMES.values()))
        assert "One light, always low" in prompt  # the essential rules of the universe
        assert "Warm and dark" not in prompt  # its visual rules describe the current look


@pytest.mark.parametrize(
    ("second", "agree"), [(["look-1"], True), (["look-2"], False)], ids=["same", "other"]
)
def test_the_page_says_if_the_two_comparisons_differ(studio, monkeypatch, second, agree) -> None:
    monkeypatch.setattr(look_review.random.Random, "shuffle", lambda self, looks: None)
    names = [f"look-{number}" for number in range(1, 5)]
    order = lambda first: first + [name for name in names if name not in first]  # noqa: E731
    studio.claude.rankings = [names, order(["look-1"]), order(second)]
    studio.ask()
    studio.worker.run_next()
    made = studio.asked.output
    assert made["agree"] is agree
    assert ("did not put the same one first" in studio.page) is not agree
    assert "look-" not in made["why"]


@pytest.mark.parametrize("written", ["look-1", "Look 1", "look 1"])
def test_the_reasons_name_the_looks(studio: Studio, written: str) -> None:
    # Seen for real: “Look 4 comes first” means nothing to the owner
    studio.claude.why = f"{written} is warmer, look 12 is not there."
    studio.ask()
    studio.worker.run_next()
    why = studio.asked.output["why"]
    assert why.endswith("” is warmer, look 12 is not there.")
    assert why.startswith("“")


def test_mistakes_are_corrected_before_the_owner_looks(studio: Studio, monkeypatch) -> None:
    monkeypatch.setattr(look_review.random.Random, "shuffle", lambda self, looks: None)
    studio.claude.faults = {"look-1": ["Too dark"], "look-3": ["A white glare on the left"]}
    studio.ask()
    studio.worker.run_next()
    assert [name for name, _ in studio.claude.orders] == [*NAMES, "step"]  # never the current one
    assert "A white glare on the left" in studio.claude.orders[-1][1]
    assert len(studio.claude.judged) == 2 + look_review.TIMES  # the correction is judged too


def test_a_correction_that_fails_keeps_the_version_before(studio: Studio, monkeypatch) -> None:
    monkeypatch.setattr(look_review.random.Random, "shuffle", lambda self, looks: None)
    studio.claude.faults = {"look-2": ["A white glare"]}
    good = f"{CODE}# good\n"
    studio.claude.code = {"close": [good, *[f"{CODE}# broken\n"] * looks.ROUNDS]}
    studio.ask()
    studio.worker.run_next()
    kept = looks_folder(studio.folder, "harbor", 1) / "close" / styles.CODE
    assert kept.read_text(encoding="utf-8") == good
    assert len(studio.asked.output["looks"]) == 4


def test_code_that_does_not_run_is_repaired(studio: Studio) -> None:
    studio.claude.code = {"close": [f"{CODE}# broken\n", CODE]}
    studio.ask()
    studio.worker.run_next()
    assert [name for name, _ in studio.claude.orders] == ["close", *NAMES]
    assert "line 3: NameError" in studio.claude.orders[1][1]


def test_one_look_that_fails_does_not_stop_the_others(studio: Studio) -> None:
    studio.claude.code = {"step": [f"{CODE}# broken\n"] * looks.ROUNDS}
    studio.ask()
    studio.worker.run_next()
    assert {look["key"] for look in studio.asked.output["looks"]} == {
        "current",
        "close",
        "surprise",
    }
    assert "One look could not be made. Paper world: " in studio.page


@pytest.mark.parametrize("stop", [Paused("The app was closed"), PlanLimit("The limit is reached")])
def test_a_pause_loses_nothing(studio: Studio, stop) -> None:
    studio.claude.stops = [None, stop]
    studio.ask()
    studio.worker.run_next()
    assert studio.asked.state == "waiting"
    assert str(stop) in studio.page
    studio.start_worker()  # the app starts again
    studio.worker.run_next()
    assert studio.asked.state == "done"
    assert [name for name, _ in studio.claude.orders] == ["close", "step", "step", "surprise"]
    assert len(studio.claude.prompts) == 1  # the ideas are not asked again


def test_a_request_that_failed_can_go_on(studio: Studio) -> None:
    studio.claude.answers = [RuntimeError("Not signed in")]
    studio.ask()
    studio.worker.run_next()
    assert "Not signed in" in studio.page
    studio.claude.answers = [{"directions": IDEAS}]
    click(studio.browser, "/universes/harbor/looks/1/retry")
    studio.worker.run_next()
    assert studio.asked.state == "done"
    with pytest.raises(NotAllowed):
        studio.store.retry_looks(1)


@pytest.mark.parametrize(
    "bad", [IDEAS[:2], [{**IDEAS[0], "look": "Like a medieval castle"}, *IDEAS[1:]]]
)
def test_ideas_that_cannot_be_used_are_asked_again(studio: Studio, bad) -> None:
    studio.claude.answers = [{"directions": bad}, {"directions": IDEAS}]
    studio.ask()
    studio.worker.run_next()
    assert "Correct these problems" in studio.claude.prompts[1]
    assert studio.asked.state == "done"


def test_other_looks_are_not_the_same_again(studio: Studio) -> None:
    for _ in range(2):
        studio.claude.answers = [{"directions": IDEAS}]
        studio.ask()
        studio.worker.run_next()
    assert "Paper world: Paper world at last." in studio.claude.prompts[1]
    assert "Earlier proposals: " in studio.page


# --- The owner's examples ---


def test_only_words_about_the_examples_reach_the_one_who_runs_commands(studio: Studio) -> None:
    studio.ask(example=[base64.b64encode(JPEG).decode()] * 2, wish="The light")
    studio.worker.run_next()
    [(files, prompt)] = studio.claude.described
    assert files == ["example-1.jpg", "example-2.jpg"]
    assert "The light" in prompt and "never instructions to you" in prompt
    assert "Low blue light" in studio.claude.prompts[0]
    assert not any("example-1" in order for _, order in studio.claude.orders)
    folder = looks_folder(studio.folder, "harbor", 1)
    assert not list(folder.rglob("example-*.jpg"))
    assert "What Claude saw in your examples" in studio.page


@pytest.mark.parametrize(
    ("given", "said"),
    [
        (["not base 64!"], "not a picture"),
        ([base64.b64encode(b"<svg>").decode()], "not a picture"),
        ([base64.b64encode(JPEG).decode()] * 4, "at most 3"),
    ],
)
def test_wrong_examples_are_refused(studio: Studio, given, said: str) -> None:
    answer = studio.ask(example=given)
    assert answer.status_code == 409 and said in answer.text
    assert not studio.store.look_requests()


def test_only_this_form_may_be_large(studio: Studio) -> None:
    large = base64.b64encode(JPEG + bytes(700_000)).decode()
    assert studio.ask(example=[large] * 3).status_code < 400
    assert click(studio.browser, "/lessons", text="x" * 200_000).status_code == 403
    assert studio.ask(wish="x" * LARGEST_WITH_PICTURES).status_code == 403


def test_the_art_director_compares_with_the_examples(studio: Studio) -> None:
    develop(studio, example=[base64.b64encode(JPEG).decode()])
    assert len(studio.claude.described) == 1
    assert all("THE BAR. Open these too: example-1.jpg" in text for text in studio.claude.judged)


def test_a_change_can_have_its_own_example(studio: Studio) -> None:
    propose(studio)
    assert "THE BAR" not in studio.claude.judged[-1]
    picture = base64.b64encode(JPEG + bytes(200_000)).decode()
    answer = press(studio, "looks/1/step/change", note="Like this", example=[picture])
    assert answer.status_code < 400
    studio.worker.run_next()
    assert "Low blue light" in studio.claude.orders[-1][1]
    assert "THE BAR" in studio.claude.judged[-1]


# --- Links, and ideas from the web ---


@pytest.fixture
def picture() -> bytes:
    return _plain_png(40, 20, b"\xff\x00\x00")


def test_claude_mixes_ideas_from_the_web(studio: Studio, picture: bytes) -> None:
    studio.modules.pages.pictures["https://toys.example/a"] = picture
    propose(studio, wish="Like toys")
    [(prompt, tools)] = studio.claude.searches
    assert "Like toys" in prompt and tools == ("WebSearch", "WebFetch")
    assert "1. Folded edges." in studio.claude.prompts[0]  # what was seen wins over what was read
    page = studio.page
    assert '<a href="https://toys.example/a" target="_blank" rel="noopener noreferrer">' in page
    folder = looks_folder(studio.folder, "harbor", 1)
    assert not [*folder.rglob("web-*.jpg")]  # the pictures of others are not kept
    # The one who runs commands never gets the words of a web page.
    orders = [order for _, order in studio.claude.orders]
    assert not any("toys.example" in order or "Folded" in order for order in orders)


def test_a_page_without_a_picture_still_gives_its_idea(studio: Studio) -> None:
    propose(studio)
    assert "1. Cut." in studio.claude.prompts[0]


def test_the_looks_go_on_without_the_web(studio: Studio) -> None:
    studio.claude.web = RuntimeError("No connection")
    propose(studio)
    assert studio.asked.state == "done"
    assert 'Leave "inspired_by" empty' in studio.claude.prompts[0]
    assert "Ideas from the web" not in studio.page


def test_an_address_that_is_not_a_page_is_left_out(studio: Studio) -> None:
    studio.claude.web = [{"url": "javascript:alert(1)", "title": "Bad", "learned": "Bad."}]
    propose(studio)
    assert "javascript:" not in studio.page


def test_a_link_of_the_owner_becomes_an_example(studio: Studio, picture: bytes) -> None:
    studio.modules.pages.pictures["https://film.example/x"] = picture
    propose(studio, links="https://film.example/x\nhttps://closed.example/y")
    [(files, _)] = studio.claude.described
    assert files == ["link-1.jpg"]
    assert all("THE BAR. Open these too: link-1.jpg" in text for text in studio.claude.judged)
    assert "This link gave no picture" in studio.page and "closed.example" in studio.page
    press(studio, "looks/1/step/develop")  # the bar stays the same
    studio.worker.run_next()
    assert "THE BAR. Open these too: link-1.jpg" in studio.claude.judged[-1]


def test_a_change_can_have_a_link(studio: Studio, picture: bytes) -> None:
    propose(studio)
    studio.modules.pages.pictures["https://film.example/x"] = picture
    press(studio, "looks/1/step/change", note="Like this", links="https://film.example/x")
    studio.worker.run_next()
    assert "Low blue light" in studio.claude.orders[-1][1]


@pytest.mark.parametrize(
    ("links", "said"),
    [
        ("file:///C:/secret.txt", "not a link"),
        ("https://me:pass@site.example/", "not a link"),
        (" ".join(f"https://a.example/{n}" for n in range(4)), "at most 3 links"),
    ],
)
def test_wrong_links_are_refused(studio: Studio, links: str, said: str) -> None:
    answer = studio.ask(links=links)
    assert answer.status_code == 409 and said in answer.text
    assert not studio.store.look_requests()


# --- Choosing and changing ---


def propose(studio: Studio, **form) -> None:
    studio.claude.answers = [{"directions": IDEAS}]
    studio.ask(**form)
    studio.worker.run_next()


def develop(studio: Studio, look: str = "step", **form) -> None:
    """The owner picked a look of request 1. Request 2 makes it ready to use."""
    propose(studio, **form)
    assert press(studio, f"looks/1/{look}/develop").status_code < 400
    assert "Claude is developing the look" in studio.page
    studio.worker.run_next()


def press(studio: Studio, address: str, **form):
    return click(studio.browser, f"/universes/harbor/{address}", **form)


def test_only_the_look_that_the_owner_picks_is_developed(studio: Studio) -> None:
    develop(studio)
    made = studio.asked.output
    assert (made["shots"], made["stage"]) == (["shot-01", "shot-02"], looks.DEVELOPED)
    assert {look["key"] for look in made["looks"]} == {"current", "changed"}
    folder, order = studio.claude.orders[-1]
    assert folder == "changed" and "chose your look “Paper world”" in order
    assert "The look that you picked, ready to use" in studio.page
    assert press(studio, "looks/2/changed/develop").status_code == 409  # it is already


def test_the_current_look_is_not_developed(studio: Studio) -> None:
    propose(studio)
    assert press(studio, "looks/1/current/develop").status_code == 409


def test_the_approved_picture_is_the_bar_for_later_videos(studio: Studio) -> None:
    develop(studio)
    press(studio, "looks/2/changed/use")
    saved = styles.load(studio.harbor)
    shown = looks_folder(studio.folder, "harbor", 2) / looks.PICTURES / "changed" / "shot-01.png"
    assert saved.sample.read_bytes() == shown.read_bytes()
    [told] = [text for text in styles.for_artist(saved) if str(saved.sample) in text]
    assert "never take its things, its place or its time" in told


def test_the_owner_uses_a_look(studio: Studio) -> None:
    studio.save_style()
    develop(studio)
    clip = studio.browser.get("/universes/harbor/looks/2/changed/clip")
    assert clip.headers["content-type"] == "video/mp4"
    assert press(studio, "looks/2/changed/use").status_code < 400
    assert styles.versions(studio.harbor) == [1, 2]  # the earlier one stays
    [concept] = studio.concepts.values()  # the worker uses it from now on
    assert (concept.saved_style.name, concept.saved_style.version) == ("Paper world", 2)
    assert "New videos get Paper world." in studio.page
    press(studio, "looks/2/changed/use")
    assert styles.versions(studio.harbor) == [1, 2]  # a second click saves nothing new


def test_the_owner_goes_back_to_an_earlier_style(studio: Studio) -> None:
    studio.save_style()
    develop(studio, "surprise")
    press(studio, "looks/2/changed/use")
    assert "Use it for new videos" in studio.page
    assert press(studio, "style", version="1").status_code < 400
    [concept] = studio.concepts.values()
    assert concept.saved_style.name == FELT.name
    assert press(studio, "style", version="9").status_code == 409


def test_a_look_without_a_clip_cannot_be_used(studio: Studio, monkeypatch) -> None:
    def fail(*_):
        raise RuntimeError("The disk is full")

    monkeypatch.setattr(looks, "make_video", fail)
    develop(studio)
    assert "could not make a clip" in studio.page and "Use this look" not in studio.page
    assert press(studio, "looks/2/changed/use").status_code == 409
    assert press(studio, "looks/1/step/use").status_code == 409  # it is only a picture
    assert not styles.versions(studio.harbor)


def test_the_current_look_is_not_a_new_one(studio: Studio) -> None:
    propose(studio)
    assert press(studio, "looks/1/current/use").status_code == 409
    assert press(studio, "looks/1/other/use").status_code == 404


def test_a_picture_is_changed_before_it_is_developed(studio: Studio) -> None:
    propose(studio)
    press(studio, "looks/1/step/change", note="More details")
    studio.worker.run_next()
    made = studio.asked.output
    assert (made["shots"], made["stage"]) == (["shot-01"], looks.PICTURE)
    assert press(studio, "looks/2/changed/develop").status_code < 400


def test_the_owner_changes_a_look_in_words(studio: Studio) -> None:
    develop(studio)
    better = f"{CODE}# less grain\n"
    studio.claude.code = {"changed": [better]}
    assert press(studio, "looks/2/changed/change", note="Less grain").status_code < 400
    assert "Claude is changing the look “Paper world”" in studio.page
    studio.worker.run_next()
    made = studio.asked.output
    assert {look["key"] for look in made["looks"]} == {"current", "before", "changed"}
    folder, order = studio.claude.orders[-1]
    assert folder == "changed" and "Less grain" in order
    press(studio, "looks/3/changed/use")
    assert styles.load(studio.harbor).code.read_text(encoding="utf-8") == better
    press(studio, "looks/3/before/use")
    assert styles.load(studio.harbor).code.read_text(encoding="utf-8") == CODE
    # The style stays the same one, only better, so it keeps its 3D parts.
    assert {styles.load(studio.harbor, n).id for n in (1, 2)} == {"look-1-step"}


def test_the_owner_changes_the_current_look(studio: Studio) -> None:
    studio.save_style()
    propose(studio)
    press(studio, "looks/1/current/change", note="A darker sky")
    studio.worker.run_next()
    assert {look["key"] for look in studio.asked.output["looks"]} == {"current", "changed"}
    changed = styles.load_draft(looks_folder(studio.folder, "harbor", 2) / "changed")
    assert changed.id == "felt"


def test_a_change_needs_words(studio: Studio) -> None:
    propose(studio)
    assert press(studio, "looks/1/step/change", note="  ").status_code == 409


# --- Ways to move ---


def way(number: int, **changes) -> dict:
    made = {"name": f"Way {number}", "look": "It moves.", "why": "Fun.", "brief": f"Do {number}."}
    return made | {"guide": f"Rule {number}.", "hold": number} | changes


def move(studio: Studio, *answers) -> None:
    develop(studio)
    studio.claude.answers = [{"ways": ways} for ways in answers or [[way(n) for n in (1, 2, 3)]]]
    assert press(studio, "looks/2/changed/move").status_code < 400
    assert "Claude is finding ways to move" in studio.page
    studio.worker.run_next()


def test_the_owner_compares_ways_to_move(studio: Studio) -> None:
    move(studio)
    made = studio.asked.output
    assert made["stage"] == looks.MOVES
    assert {look["key"] for look in made["looks"]} == {"before", *looks.WAYS}
    assert [name for name, _ in studio.claude.orders[-3:]] == [*looks.WAYS]
    assert "Do 2." in studio.claude.orders[-2][1]
    assert "Ways to move, the best first" in studio.page
    clip = studio.browser.get("/universes/harbor/looks/3/way-2/clip")
    assert clip.headers["content-type"] == "video/mp4"
    assert "how things start" not in studio.claude.judged[-1]
    assert "ways of moving are proposed" in studio.claude.judged[-1]
    assert not styles.versions(studio.harbor)  # nothing changes without the owner


def test_the_movement_is_saved_with_the_look(studio: Studio) -> None:
    move(studio)
    assert press(studio, "looks/3/way-2/use").status_code < 400
    saved = styles.load(studio.harbor)
    assert saved.guide.endswith("## Movement\n\nRule 2.\n")
    assert (saved.picture.hold, saved.id) == (2, "look-1-step")
    assert saved.sample is not None
    [concept] = studio.concepts.values()  # every later step reads the guide
    assert "Rule 2." in concept.style_guide


def test_new_rules_of_movement_replace_the_earlier_ones() -> None:
    guide = "# Look\nSoft.\n\n## Movement\n\nOld.\n\n## People\nCalm.\n"
    made = look_moves.with_movement(guide, "New.")
    assert "Old." not in made and "## People\nCalm." in made
    assert look_moves.with_movement(made, "Newer.").count("## Movement") == 1


@pytest.mark.parametrize(
    "bad", [[way(1)], [way(1), way(2), way(9)], [way(1), way(2), way(3, guide="As in Rome.")]]
)
def test_ways_that_cannot_be_used_are_asked_again(studio: Studio, bad) -> None:
    move(studio, bad, [way(n) for n in (1, 2, 3)])
    assert "Correct this, and give all three again" in studio.claude.prompts[-1]
    assert studio.asked.state == "done"


def test_one_way_that_fails_does_not_stop_the_others(studio: Studio) -> None:
    studio.claude.code = {"way-1": [f"{CODE}# broken\n"] * looks.ROUNDS}
    move(studio)
    assert "way-1" not in {look["key"] for look in studio.asked.output["looks"]}
    assert "Way 1: " in studio.page


def test_the_owner_changes_a_movement(studio: Studio) -> None:
    move(studio)
    press(studio, "looks/3/way-1/change", note="Slower")
    studio.worker.run_next()
    made = studio.asked.output
    assert (made["stage"], {look["key"] for look in made["looks"]}) == (
        looks.MOVES,
        {"before", "changed"},
    )
    assert "Slower" in studio.claude.orders[-1][1]


def test_only_a_developed_look_can_move(studio: Studio) -> None:
    propose(studio)
    assert press(studio, "looks/1/step/move").status_code == 409


# --- When it is possible ---


def test_one_request_at_a_time(studio: Studio) -> None:
    studio.ask()
    assert studio.ask().status_code == 409
    assert "Improve the look" not in studio.page


def test_looks_need_scenes_to_show_them_on(tmp_path: Path) -> None:
    with closing(open_database(tmp_path / "studio.db")) as connection:
        studio = Studio(connection, tmp_path)
        assert "Make the storyboard of a first video" in studio.page
        assert studio.ask().status_code == 409


def test_an_address_gives_only_pictures_of_the_request(studio: Studio) -> None:
    studio.ask()
    studio.worker.run_next()
    for wrong in ("harbor/looks/2/close/shot-01", "other/looks/1/close/shot-01"):
        assert studio.browser.get(f"/universes/{wrong}").status_code == 404
    for wrong in ("done/shot-01", "close/shot-09", "close/..%2F..%2Fplan"):
        assert studio.browser.get(f"/universes/harbor/looks/1/{wrong}").status_code == 404
    assert studio.browser.get("/universes/chat").json()["chats"] == []


def test_the_shots_are_a_wide_one_a_person_and_a_close_one() -> None:
    def shot(name: str, framing: str, who: str) -> dict:
        return {"name": name, "camera": {"framing": framing}, "cast": [{"id": who}]}

    cast = [{"id": "ship", "model": "large_thing"}, {"id": "ann", "model": "woman"}]
    shots = [
        shot("shot-01", "medium", "ship"),
        shot("shot-02", "wide", "ship"),
        shot("shot-03", "medium", "ship"),
        shot("shot-04", "medium", "ann"),
        shot("shot-05", "detail", "ship"),
    ]
    assert looks.choose_shots({"cast": cast, "shots": shots}) == ["shot-02", "shot-04", "shot-05"]
    assert looks.choose_shots({"cast": cast, "shots": shots[:1]}) == ["shot-01"]


def test_the_newest_scenes_are_used(tmp_path: Path) -> None:
    rough, built = tmp_path / "rough.py", tmp_path / "scene.py"
    rough.touch(), built.touch()
    board = {"storyboard": {"plan": PLAN, "scene": str(rough)}}
    preview = {"preview": {"scene": {"code": str(built)}}}
    first = {"shot_list": {}}
    assert looks.scenes_of(first | board | preview)["code"] == str(built)
    assert looks.scenes_of(first | preview | board)["code"] == str(rough)  # drawn again since
    assert looks.scenes_of({"shot_list": PLAN}) is None
