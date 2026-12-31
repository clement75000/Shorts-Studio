"""Saved styles: versions, mistakes in them, and which video gets which one. Blender never runs."""

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_preview import make_plan, scene
from test_universe import ROME, make_concept, write_universe

from shorts_studio import parts, real_steps, styles
from shorts_studio.blender_engine import Blender
from shorts_studio.concepts import Concept, load_concept
from shorts_studio.details import _notices
from shorts_studio.render import shots_of
from shorts_studio.settings import ConceptError
from shorts_studio.styles import Picture, Style

CODE = "SIZE = 1920\n\n\ndef improve(stage):\n    pass\n"
FELT = Style("felt", "Felt on a table", "stylized", False, "Soft felt.", "# Guide\nAll is felt.")
REAL = replace(FELT, id="film", name="Film", people="realistic", lifelike=True, look="Like a film.")


@pytest.fixture
def universe(tmp_path: Path) -> Path:
    return write_universe(tmp_path / "universes" / "harbor")


@pytest.fixture
def load(tmp_path: Path, universe: Path):
    folder = make_concept(tmp_path, ROME)
    return lambda: load_concept(folder, tmp_path / "universes")


# --- Versions ---


def test_a_universe_without_a_saved_style_keeps_the_look_of_its_concept(load, universe) -> None:
    concept = load()
    assert styles.load(universe) is None
    assert concept.saved_style is None
    assert (concept.style_id, concept.lifelike, concept.style_mark) == ("stylized", False, {})


def test_a_new_version_replaces_no_earlier_one(universe: Path) -> None:
    first = styles.save(universe, FELT, CODE)
    before = (first.folder / styles.SETTINGS).read_bytes()
    second = styles.save(universe, replace(FELT, look="Thick felt."))
    assert (first.version, second.version, styles.versions(universe)) == (1, 2, [1, 2])
    assert styles.load(universe) == second
    assert (first.folder / styles.SETTINGS).read_bytes() == before
    assert first.code.read_text(encoding="utf-8") == CODE
    assert second.code is None
    assert not list((universe / styles.FOLDER).glob(".new-*"))


def test_an_earlier_version_can_come_back(universe: Path) -> None:
    first = styles.save(universe, FELT)
    styles.save(universe, REAL)
    assert styles.choose(universe, 1) == first == styles.load(universe)
    assert styles.save(universe, FELT).version == 3  # a number is never used twice
    with pytest.raises(ConceptError, match="this file is missing"):
        styles.choose(universe, 9)


# --- Mistakes ---


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"id": "stylized"}, "id must have"),
        ({"id": "Felt 1"}, "id must have"),
        ({"people": "clay"}, "people must be"),
        ({"lifelike": "no"}, "lifelike must be"),
        ({"guide": " "}, "guide must be a text"),
        ({"name": "Medieval felt"}, "one time or story: Medieval"),
        ({"picture": Picture(view="Magic")}, "view must be"),
        ({"picture": Picture(contrast="Strong")}, "contrast must be"),
        ({"picture": Picture(view="Standard")}, "unless view is AgX"),
        ({"picture": Picture(exposure=9)}, "exposure must be"),
        ({"picture": Picture(reflections=1)}, "reflections must be"),
        ({"picture": Picture(hold=0)}, "hold must be"),
    ],
)
def test_a_wrong_style_is_refused(universe: Path, change, said: str) -> None:
    with pytest.raises(ConceptError, match=said):
        styles.save(universe, replace(FELT, **change))
    assert styles.versions(universe) == []


@pytest.mark.parametrize(
    ("code", "said"),
    [
        ("def improve(:", "cannot be read"),
        ("x = 1", "needs a function"),
        ("def improve(stage):\n    castle()", "castle"),
    ],
)
def test_wrong_code_is_refused(universe: Path, code: str, said: str) -> None:
    with pytest.raises(ConceptError, match=said):
        styles.save(universe, FELT, code)


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"version": 2}, "another version"),
        ({"extra": 1}, "missing or unknown"),
        ({"picture": {"blur": 1}}, "missing or unknown"),
        ({"picture": {"hold": 99}}, "hold must be"),
    ],
)
def test_a_broken_file_is_explained(load, universe: Path, change, said: str) -> None:
    path = styles.save(universe, FELT).folder / styles.SETTINGS
    saved = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(saved | change), encoding="utf-8")
    with pytest.raises(ConceptError, match=f"harbor/styles/1/style.json: .*{said}"):
        load()


def test_a_style_needs_people_that_the_kit_has(tmp_path: Path, universe: Path) -> None:
    styles.save(universe, REAL)
    source = Path(__file__).parent / "concepts" / "tiny_stories"
    folder = make_concept(tmp_path, source)
    with pytest.raises(ConceptError, match="Film needs realistic people"):
        load_concept(folder, tmp_path / "universes")


# --- Which video gets which style ---


def test_new_videos_get_the_current_style(load, universe: Path) -> None:
    styles.save(universe, FELT)
    concept = load()
    assert "Soft felt." in concept.style_guide
    assert "All is felt." in concept.style_guide
    assert concept.style_mark == {"style_version": 1}


def test_a_video_keeps_the_style_of_its_shot_list(load, universe: Path) -> None:
    plain = load()
    styles.save(universe, FELT)
    old_video = load().style_mark
    styles.save(universe, REAL)
    concept = load()
    assert concept.style == "realistic"
    assert concept.for_plan(concept.style_mark) is concept
    assert concept.for_plan(old_video).saved_style.id == "felt"
    assert concept.for_plan(old_video).for_plan(concept.style_mark) == concept
    assert concept.for_plan({}) == plain  # made before the first saved style
    assert plain.for_plan(old_video).look == "Soft felt."


def seen_by(step: str, concept: Concept, folder: Path, monkeypatch, **job) -> Concept:
    """The concept that a step gets."""
    got = []
    name = {"shot_list": "plan_shots", "preview": "make_preview"}[step]
    monkeypatch.setattr(real_steps, name, lambda _, concept: got.append(concept))
    given = {"results": {}, "history": []} | job
    project = SimpleNamespace(concept=concept.id)
    place = folder / "videos" / "1" / step / "1"
    monkeypatch.setattr(real_steps.style_rules, "match", lambda job, concept: False)
    steps = real_steps.real_functions({concept.id: concept})
    steps[step](SimpleNamespace(step=step, project=project, folder=place, **given))
    return got[0]


def test_every_step_uses_the_style_of_the_video(load, universe, tmp_path, monkeypatch) -> None:
    styles.save(universe, FELT)
    styles.save(universe, REAL)
    concept, old = load(), {"style_version": 1}
    see = lambda step, **job: seen_by(step, concept, tmp_path, monkeypatch, **job)  # noqa: E731
    assert see("shot_list").style_id == "film"
    assert see("shot_list", history=[old]).style_id == "felt"  # planned again after a note
    assert see("preview", results={"shot_list": old}).style_id == "felt"
    assert see("preview", results={"shot_list": {"seconds": 1}}).style_id == "stylized"


# --- What depends on the style ---


def test_parts_of_another_style_are_never_offered(load, universe: Path) -> None:
    setting = {"country": "GB", "town": "", "first_year": 1923, "last_year": 1923}
    for style in ("stylized", "felt"):
        part = universe / parts.FOLDER / style
        part.mkdir(parents=True)
        label = setting | {"style": style, "video": 1, "kind": "thing", "what": "A desk"}
        (part / parts.LABEL).write_text(json.dumps(label), encoding="utf-8")
        (part / parts.SOURCE).write_text("", encoding="utf-8")
    names = lambda: [folder.name for folder, _ in parts.find(load(), setting)]  # noqa: E731
    assert names() == ["stylized"]
    styles.save(universe, FELT)
    assert names() == ["felt"]
    styles.save(universe, replace(FELT, look="Better felt."))
    assert names() == ["felt"]  # an improved style keeps its parts


@pytest.mark.parametrize("lifelike", [True, False])
def test_the_label_follows_the_style_and_not_its_people(load, universe, lifelike: bool) -> None:
    styles.save(universe, replace(REAL, lifelike=lifelike))
    job = SimpleNamespace(
        project=SimpleNamespace(language="en"), results={"shot_list": {"cast": []}}
    )
    assert len(_notices(job, load())) == lifelike


def test_blender_gets_the_style_after_the_work_of_claude(load, universe, tmp_path) -> None:
    styles.save(universe, FELT, CODE)
    concept, plan = load(), make_plan()
    place = next(iter(concept.kit.places))
    plan["cast"], plan["shots"] = [], [plan["shots"][0] | {"place": place, "cast": []}]
    plan["shots"][0]["light"] = next(iter(concept.kit.lights))
    made = shots_of(SimpleNamespace(results={"shot_list": plan}), concept)
    assert made[0].scene["saved_style"] == str(concept.saved_style.folder)
    assert (
        "saved_style"
        not in shots_of(SimpleNamespace(results={"shot_list": plan}), concept.with_style(None))[
            0
        ].scene
    )
    shot = scene(make_plan(), 0)
    shot.scene["saved_style"] = str(concept.saved_style.folder)
    command = Blender(tmp_path, blender=Path("blender")).try_command(shot, tmp_path / "plan.json")
    assert command[command.index("--saved-style") + 1] == str(concept.saved_style.folder.resolve())
    assert "--saved-style" not in Blender(tmp_path, blender=Path("blender")).try_command(
        scene(make_plan(), 0), tmp_path / "plan.json"
    )


def test_other_pictures_are_made_only_when_the_style_changes_them(universe, tmp_path) -> None:
    engine = Blender(tmp_path, blender=Path("blender"))

    def pictures(style: Style | None, code: str | None = CODE) -> str:
        shot = scene(make_plan(), 0)
        if style:
            shot.scene["saved_style"] = str(styles.save(universe, style, code).folder)
        return engine.frames_folder(shot, 40).name

    first = pictures(FELT)
    assert first != pictures(None)
    assert first == pictures(replace(FELT, guide="Other words."))
    assert first != pictures(replace(FELT, picture=Picture(hold=2)))
    assert first != pictures(FELT, f"{CODE}\n")


def test_the_artist_learns_about_the_code_of_the_style(universe: Path) -> None:
    assert styles.for_artist(None) == styles.for_artist(styles.save(universe, FELT)) == []
    saved = styles.save(universe, FELT, CODE)
    assert str(saved.code) in styles.for_artist(saved)[0]
