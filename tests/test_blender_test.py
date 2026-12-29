"""Checks the measurements of the one-shot Blender test. Blender itself is never started."""

import json
from pathlib import Path

import pytest
import run


def frames(*durations: float, start: float = 100.0) -> list[dict]:
    events, now = [], start
    for number, duration in enumerate(durations, 1):
        events.append({"event": "frame_started", "frame": number, "time": now})
        now += duration
        events.append({"event": "frame_saved", "frame": number, "time": now})
    return events


def test_first_frame_is_left_out_of_the_average() -> None:
    result = run.measure(frames(12, 4, 6), launched=90)
    assert result["first_frame_seconds"] == 12
    assert result["average_frame_seconds"] == 5
    assert result["slowest_frame_seconds"] == 6
    # 10 s before the first frame, plus the 7 s that it took above the average.
    assert result["startup_seconds"] == 17
    assert result["video_hours"] == round((840 * 5 + 8 * 17) / 3600, 2)


def test_one_frame_is_not_enough_for_an_estimate() -> None:
    assert run.measure(frames(12), launched=90) == {"frames": 1}


def test_unfinished_frame_is_not_counted() -> None:
    assert run.frame_times(frames(3, 4)[:-1]) == [3]


def test_events_cut_by_a_crash_can_still_be_read(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    path.write_text(json.dumps({"event": "started"}) + '\n{"event": "fra', encoding="utf-8")
    assert run.read_events(path) == [{"event": "started"}]
    assert run.read_events(tmp_path / "missing.jsonl") == []


@pytest.mark.parametrize(
    ("complete", "hours", "peak", "expected"),
    [
        (True, 8, 5120, "No rented GPU"),
        (True, 8.1, 5120, "more than 8 hours"),
        (True, 2, 5121, "more than 5 GB"),
        (True, 2, None, "could not be measured"),
        (False, 2, 3000, "did not finish"),
        (True, None, 3000, "did not finish"),
    ],
)
def test_verdict_follows_the_plan(complete, hours, peak, expected) -> None:
    assert expected in run.verdict(complete, hours, peak)


def test_blender_that_does_not_exist_is_not_accepted(tmp_path: Path) -> None:
    assert run.find_blender(tmp_path / "blender.exe") is None


def test_card_answer_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    class Answer:
        returncode = 0
        stdout = "NVIDIA GeForce GTX 1660 Ti, 621.47, 6144\n"

    monkeypatch.setattr(run.shutil, "which", lambda _: "nvidia-smi")
    monkeypatch.setattr(run.subprocess, "run", lambda *_, **__: Answer)
    assert run.ask_card("name", "driver_version", "memory.total") == [
        "NVIDIA GeForce GTX 1660 Ti",
        "621.47",
        "6144",
    ]


def test_missing_nvidia_smi_gives_no_measurement(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run.shutil, "which", lambda _: None)
    assert run.vram_used() is None


def test_summary_of_a_failed_run_can_be_written() -> None:
    nothing = {"blender": None, "graphics": {}, "frames": 0}
    eevee = nothing | {"vram_before_mib": None, "vram_peak_mib": None}
    report = {"eevee": eevee, "card": None, "frames_expected": 48, "quick": False}
    report["verdict"] = run.verdict(False, None, None)
    assert "did not finish" in run.summary(report)
