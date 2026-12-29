import pytest

from shorts_studio.steps import STEPS, check_steps


def test_all_steps_and_the_marble_race_are_accepted() -> None:
    check_steps([step.name for step in STEPS])
    race = "market_study idea shot_list preview render edit details final_approval publish"
    check_steps(race.split())


@pytest.mark.parametrize(
    ("steps", "problem"),
    [
        ([], "at least one"),
        (["idea", "dance"], "dance"),
        (["script", "idea"], "order"),
        (["idea", "idea"], "at most once"),
        (["edit", "publish"], "final approval"),
    ],
)
def test_wrong_lists_are_refused(steps: list[str], problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        check_steps(steps)
