import json
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest
from library import CONCEPTS, NO_UNIVERSES

from shorts_studio.concepts import load_concept
from shorts_studio.database import open_database
from shorts_studio.facts import (
    contains,
    excerpts,
    independent,
    judge,
    only_origin,
    site,
)
from shorts_studio.fakes import fake_modules
from shorts_studio.modules import PlanLimit
from shorts_studio.real_steps import real_functions
from shorts_studio.store import Store
from shorts_studio.worker import Worker

CONCEPT = load_concept(CONCEPTS / "last_60_seconds", NO_UNIVERSES)
CURTAIN = "a soldier who was running about saw his feet beneath the curtain"
GUARD = "the guard then carried Claudius to their camp outside the city"

ONE = "https://www.museum.example/claudius"
TWO = "https://history.university.example/claudius"
THREE = "https://press.example.org/claudius"
TEXTS = {
    ONE: f"Life of Claudius. By chance, {CURTAIN}, and pulled him out. Later, {GUARD}.",
    TWO: f"In this account “A soldier, who was running about,\nsaw his feet[12] beneath the "
    f"curtain”. We also know that {GUARD}.",
    THREE: "Other writers do not mention any curtain in the palace at all on that day.",
}


def source(url: str) -> dict:
    return {
        "url": url,
        "title": f"Page {url}",
        "publisher": f"Publisher of {site(url)}",
        "kind": "academic",
    }


def found(*claims: tuple[str, list[str]]) -> dict:
    return {"claims": [{"text": t, "sources": [source(u) for u in urls]} for t, urls in claims]}


def proof(page: int, passage: str = CURTAIN, verdict="supports", origin="") -> dict:
    return {"page": page, "verdict": verdict, "passage": passage, "origin": origin}


def review(label: str, *evidence: dict, claim: int = 1, wording: str = "") -> dict:
    item = {"claim": claim, "label": label, "reason": "Because", "wording": wording}
    return {"claims": [item | {"evidence": list(evidence)}]}


RESEARCH = {
    "claims": [{"text": "Claudius hid behind a curtain.", "pages": [1, 2, 3]}],
    "pages": {n: source(url) for n, url in enumerate(TEXTS, 1)},
}
PAGES = dict(enumerate(TEXTS.values(), 1))


def decide(answer) -> dict:
    [claim] = judge(RESEARCH, PAGES, answer)
    return claim


# --- The rules ---


def test_two_independent_sources_confirm_a_claim() -> None:
    claim = decide(review("confirmed", proof(1, origin="Museum"), proof(2, origin="Dr. Smith")))
    assert claim["label"] == "confirmed"
    assert [s["url"] for s in claim["sources"]] == [ONE, TWO]


def test_one_source_is_not_enough() -> None:
    claim = decide(review("confirmed", proof(1)))
    assert claim["label"] == "unproven"
    assert "Only 1 independent source" in claim["note"]


def test_invented_passage_does_not_count() -> None:
    invented = "Claudius wept quietly while the soldiers searched every room"
    claim = decide(review("confirmed", proof(1), proof(2, invented)))
    assert claim["label"] == "unproven"
    assert claim["passages_not_found"] == 1


@pytest.mark.parametrize(
    "bad",
    [
        proof(9),
        proof(2, "saw his feet"),  # too short to prove anything
        proof(2, verdict="maybe"),
        "not even an object",
        {},
    ],
)
def test_wrong_evidence_does_not_count(bad) -> None:
    assert decide(review("confirmed", proof(1), bad))["label"] == "unproven"


def test_same_page_twice_counts_once() -> None:
    assert decide(review("confirmed", proof(1), proof(1, GUARD)))["label"] == "unproven"


def test_checked_contradiction_makes_a_claim_disputed() -> None:
    against = proof(3, "Other writers do not mention any curtain", "contradicts")
    claim = decide(review("confirmed", proof(1, origin="A"), proof(2, origin="B"), against))
    assert claim["label"] == "disputed"
    assert claim["wording"]


def test_single_ancient_account_must_be_named_in_the_video() -> None:
    evidence = proof(1, origin="Suetonius"), proof(2, origin="Suetonius, Life of Claudius")
    claim = decide(review("confirmed", *evidence))
    assert claim["label"] == "disputed"
    assert claim["wording"] == "according to Suetonius"


def test_claim_that_already_names_its_author_is_confirmed() -> None:
    same = [source(ONE) | {"origin": "Suetonius"}, source(TWO) | {"origin": "Suetonius"}]
    assert only_origin(same, "Claudius hid.") == "Suetonius"
    assert only_origin(same, "Suetonius writes that Claudius hid.") is None
    assert only_origin([same[0], source(TWO) | {"origin": "Josephus"}], "Claudius hid.") is None
    assert only_origin([same[0], source(TWO) | {"origin": ""}], "Claudius hid.") is None


def test_legend_needs_sources_and_a_wording() -> None:
    assert decide(review("legend", proof(1)))["label"] == "unproven"
    claim = decide(review("legend", proof(1), proof(2)))
    assert (claim["label"], claim["wording"]) == ("legend", "according to legend")


@pytest.mark.parametrize("answer", [None, {}, {"claims": "x"}, {"claims": [None]}, review("sure")])
def test_unclear_review_proves_nothing(answer) -> None:
    assert decide(answer)["label"] == "unproven"


def test_same_site_or_publisher_counts_once() -> None:
    assert site("https://en.history.example.com/a") == site("http://www.example.com/b")
    assert site("https://a.ox.ac.uk/") == "ox.ac.uk"
    pair = [source("https://a.example.com/"), source("https://b.example.com/")]
    assert independent(pair) == 1
    other = source("https://other.example.org/")
    assert independent([*pair, other]) == 2
    # The third source links the first two together.
    bridge = {"url": pair[0]["url"], "publisher": other["publisher"]}
    assert independent([pair[0], other, bridge]) == 1


# --- Looking for a passage ---


def test_punctuation_line_breaks_and_notes_do_not_matter() -> None:
    assert contains(TEXTS[TWO], CURTAIN)
    assert not contains(TEXTS[THREE], CURTAIN)
    assert not contains(TEXTS[ONE], CURTAIN.replace("feet", "hands"))
    assert not contains(TEXTS[ONE], "")
    assert not contains("xone two three four five sixx", "one two three four five six")


def test_excerpts_find_the_right_part_of_a_long_page() -> None:
    filler = "The empire had many provinces and many roads. " * 2000
    text = f"{filler} Claudius hid behind a curtain in the palace. {filler}"
    chosen = excerpts(text, "Claudius hid behind a curtain.")
    assert any("behind a curtain in the palace" in piece for piece in chosen)
    assert sum(map(len, chosen)) < 15_000
    assert "".join(excerpts("x" * 5000, "nothing"))  # one endless word


# --- The whole step ---


class Studio:
    def __init__(self, connection, folder: Path):
        self.folder, self.store, self.modules = folder, Store(connection), fake_modules()
        self.worker = Worker(
            self.store, real_functions({CONCEPT.id: CONCEPT}), self.modules, folder
        )
        self.modules.pages.texts = dict(TEXTS)
        self.video = self.store.create_project(CONCEPT.id, "x", ["idea", "fact_check"], theme="x")
        idea = {"title": "Behind the Curtain", "story": "S", "opening": "O", "caution": "C"}
        attempt = self.store.start(self.video, "idea")
        self.store.finish(attempt, {"ideas": [{}, idea | {"end_point": "He is found"}]})
        self.store.approve(self.video, "idea", attempt, choice=1)

    def check(self, *answers):
        self.modules.claude.answers = list(answers)
        assert self.worker.run_next()
        return self.store.attempts(self.video, "fact_check")[-1]


@pytest.fixture
def studio(tmp_path: Path):
    with closing(open_database(tmp_path / "studio.db")) as connection:
        yield Studio(connection, tmp_path)


GOOD = found(("Claudius hid behind a curtain.", [ONE, TWO, "https://missing.example.net/"]))
PROVEN = review("confirmed", proof(1, origin="A"), proof(2, origin="B"))


def test_chosen_story_gets_checked_facts(studio: Studio) -> None:
    done = studio.check(GOOD, PROVEN)
    assert done.state == "done"
    [claim] = done.output["claims"]
    assert claim["label"] == "confirmed"
    [unopened] = done.output["unopened"]
    assert unopened["url"] == "https://missing.example.net/"
    research, checking = studio.modules.claude.prompts
    assert "Behind the Curtain" in research
    assert "PAGE 1" in checking
    assert "feet beneath the curtain" in checking
    saved = studio.folder / "videos" / "1" / "fact_check" / "1" / "pages" / "1.txt"
    assert saved.read_text(encoding="utf-8").startswith(ONE)


def test_unreliable_sites_are_ignored(studio: Studio) -> None:
    wiki = ["https://en.wikipedia.org/wiki/Claudius", "https://someone.medium.com/x", "ftp://x.y/z"]
    failed = studio.check(found(("Claudius hid.", wiki)))
    assert "no claim with a reliable source" in failed.error


def test_sites_by_enthusiasts_are_ignored(studio: Studio) -> None:
    given = found(("Claudius hid.", [ONE, TWO]))
    given["claims"][0]["sources"][1]["kind"] = "other website"
    failed = studio.check(given, PROVEN)
    assert "No claim has enough sources" in failed.error
    assert TEXTS[TWO] not in studio.modules.claude.prompts[-1]


def test_pages_that_cannot_be_opened_fail_the_step(studio: Studio) -> None:
    failed = studio.check(found(("Claudius hid.", ["https://missing.example.net/"])))
    assert "None of the sources could be opened" in failed.error


def test_nothing_proven_fails_the_step_and_searches_again(studio: Studio) -> None:
    assert "No claim has enough sources" in studio.check(GOOD, review("confirmed")).error
    studio.store.retry(studio.video, "fact_check")
    assert studio.check(GOOD, PROVEN).state == "done"
    assert len(studio.modules.claude.prompts) == 4


def test_search_is_not_repeated_after_a_plan_limit(studio: Studio) -> None:
    studio.check(GOOD, PlanLimit("Limit"))
    assert studio.store.step(studio.video, "fact_check").state == "waiting"
    studio.worker._paused["fact_check"] = datetime.now(UTC)
    assert studio.check(PROVEN).state == "done"
    assert len(studio.modules.claude.prompts) == 3
    assert not list(studio.folder.rglob("research.json"))


@pytest.mark.parametrize("answer", [None, {}, {"claims": [{"text": "x"}]}, found()])
def test_incomplete_research_is_refused(studio: Studio, answer) -> None:
    failed = studio.check(json.loads(json.dumps(answer)))
    assert "Try again" in failed.error
