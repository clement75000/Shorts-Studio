"""Runs the one-shot Blender test and writes a report.

It starts Blender, records the time of each frame and the memory used on the graphics card, then
estimates a full 35-second video. It needs only Python and an NVIDIA card; see README.md.
"""

import argparse
import ctypes
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent

SHOT_FRAMES = 48  # 2 seconds at 24 frames per second
VIDEO_FRAMES = 840  # 35 seconds at 24 frames per second
VIDEO_SHOTS = 8  # assumed number of shots in a video, for the start-up time
VRAM_LIMIT_MIB = 5 * 1024
HOURS_LIMIT = 8
WANTED_VERSION = "5.2"


# --- The computer -----------------------------------------------------------------------------


def find_blender(given: Path | None) -> Path | None:
    if given:
        return given if given.is_file() else None
    usual = Path(rf"C:\Program Files\Blender Foundation\Blender {WANTED_VERSION}\blender.exe")
    if usual.is_file():
        return usual
    found = shutil.which("blender")
    return Path(found) if found else None


def blender_version(blender: Path) -> str:
    result = subprocess.run(
        [blender, "--background", "--version"], capture_output=True, text=True, timeout=120
    )
    match = re.search(r"Blender (\d+\.\d+\S*( LTS)?)", result.stdout)
    return match.group(1) if match else "unknown"


def ask_card(*fields: str) -> list[str] | None:
    """Asks nvidia-smi about the first card. Returns None if there is no answer."""
    command = shutil.which("nvidia-smi")
    if not command:
        return None
    try:
        result = subprocess.run(
            [command, "--id=0", f"--query-gpu={','.join(fields)}", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except OSError, subprocess.TimeoutExpired:
        return None
    values = [value.strip() for value in result.stdout.strip().split(",")]
    return values if result.returncode == 0 and len(values) == len(fields) else None


def vram_used() -> int | None:
    values = ask_card("memory.used")
    return int(values[0]) if values and values[0].isdigit() else None


class VramWatcher:
    """Reads the card's memory twice a second and keeps the highest value."""

    def __init__(self) -> None:
        self.before = vram_used()
        self.peak = self.before
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._watch, daemon=True)

    def _watch(self) -> None:
        while not self._stop.wait(0.5):
            used = vram_used()
            if used is not None:
                self.peak = max(used, self.peak or 0)

    def __enter__(self) -> VramWatcher:
        if self.before is not None:
            self._thread.start()
        return self

    def __exit__(self, *_) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join()


def keep_awake(on: bool) -> None:
    """Asks Windows not to sleep during the test."""
    if sys.platform == "win32":
        continuous, system_required = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(continuous | (system_required if on else 0))


# --- The measurements -------------------------------------------------------------------------


def read_events(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            break  # Blender stopped while writing this line
    return events


def frame_times(events: list[dict]) -> list[float]:
    """Seconds taken by each frame, saving included."""
    starts, times = {}, []
    for event in events:
        if event["event"] == "frame_started":
            starts[event["frame"]] = event["time"]
        elif event["event"] == "frame_saved" and event["frame"] in starts:
            times.append(event["time"] - starts.pop(event["frame"]))
    return times


def measure(events: list[dict], launched: float) -> dict:
    """Turns Blender's events into timings and an estimate for a full video."""
    times = frame_times(events)
    result = {"frames": len(times)}
    if len(times) < 2:
        return result
    first, others = times[0], times[1:]
    average = statistics.fmean(others)
    begun = next(e["time"] for e in events if e["event"] == "frame_started")
    startup = (begun - launched) + max(0.0, first - average)
    return result | {
        "first_frame_seconds": round(first, 2),
        "average_frame_seconds": round(average, 2),
        "slowest_frame_seconds": round(max(others), 2),
        "startup_seconds": round(startup, 1),
        "video_hours": round((VIDEO_FRAMES * average + VIDEO_SHOTS * startup) / 3600, 2),
    }


def verdict(complete: bool, hours: float | None, peak_mib: int | None) -> str:
    """Applies the table in section 9 of the technical plan."""
    if not complete or hours is None:
        return "The test did not finish. Send the report and the log files."
    problems = []
    if peak_mib is not None and peak_mib > VRAM_LIMIT_MIB:
        problems.append("it uses more than 5 GB of graphics memory")
    if hours > HOURS_LIMIT:
        problems.append(f"a full video would take more than {HOURS_LIMIT} hours")
    if problems:
        return f"Simplify the scene or settings and test again: {' and '.join(problems)}."
    if peak_mib is None:
        return "Fast enough, but the graphics memory could not be measured."
    return "This computer is fast enough and has enough graphics memory. No rented GPU needed."


def run_blender(blender: Path, folder: Path, engine: str, extra: list[str]) -> dict:
    """Runs Blender once. The events file is read even if Blender fails."""
    command = [blender, "--background", "--factory-startup", "--python-exit-code", "1"]
    command += ["--python", HERE / "scene.py", "--", "--engine", engine, "--out", folder, *extra]
    events_path = folder / f"{engine}_events.jsonl"
    launched, shown = time.time(), 0
    with (
        (folder / f"{engine}.log").open("w", encoding="utf-8") as log,
        VramWatcher() as vram,
        subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT) as process,
    ):
        try:
            while process.poll() is None:
                time.sleep(0.5)
                done = len(frame_times(read_events(events_path)))
                if done > shown:
                    shown = done
                    print(f"  {done} frame(s) done", end="\r", flush=True)
        except KeyboardInterrupt:
            process.kill()
            print("\n  Stopped.", end="")
    print()
    events = read_events(events_path)
    facts = {e["event"]: e for e in events if e["event"] in ("started", "ready", "graphics")}
    return {
        "complete": process.returncode == 0 and any(e["event"] == "finished" for e in events),
        "exit_code": process.returncode,
        "blender": facts.get("started", {}).get("blender"),
        "device": facts.get("ready", {}).get("device"),
        "samples": facts.get("ready", {}).get("samples"),
        "percent": facts.get("ready", {}).get("percent"),
        "graphics": {
            k: v for k, v in facts.get("graphics", {}).items() if k not in ("event", "time")
        },
        "vram_before_mib": vram.before,
        "vram_peak_mib": vram.peak,
        **measure(events, launched),
        "all_frame_seconds": [round(t, 2) for t in frame_times(events)],
    }


def summary(report: dict) -> str:
    """The report in plain words."""
    eevee, cycles, card = report["eevee"], report.get("cycles"), report["card"]

    def show(value, unit="") -> str:
        return "not measured" if value is None else f"{value}{unit}"

    lines = [
        "ONE-SHOT BLENDER TEST",
        "",
        report["verdict"],
        "",
        f"Blender:              {show(eevee['blender'])}",
        f"Graphics card:        {card['name']}, driver {card['driver']}"
        if card
        else "Graphics card:        not measured (nvidia-smi did not answer)",
        f"Used by Blender:      {eevee['graphics'].get('renderer', 'not reported')}",
        "",
        f"Frames rendered:      {eevee['frames']} of {report['frames_expected']}",
        f"First frame:          {show(eevee.get('first_frame_seconds'), ' s')}",
        f"Average frame:        {show(eevee.get('average_frame_seconds'), ' s')}",
        f"Slowest frame:        {show(eevee.get('slowest_frame_seconds'), ' s')}",
        f"Memory before:        {show(eevee['vram_before_mib'], ' MiB')}",
        f"Memory at the peak:   {show(eevee['vram_peak_mib'], ' MiB')}"
        f" (limit {VRAM_LIMIT_MIB} MiB)",
        "",
        f"Estimate for 35 s:    {show(eevee.get('video_hours'), ' hours')}"
        f" ({VIDEO_FRAMES} frames, {VIDEO_SHOTS} shots; limit {HOURS_LIMIT} hours)",
    ]
    if cycles:
        seconds = cycles["all_frame_seconds"]
        lines += [
            "",
            f"Cycles, one frame:    {show(seconds[0] if seconds else None, ' s')}"
            f" on {show(cycles['device'])}, memory peak {show(cycles['vram_peak_mib'], ' MiB')}",
        ]
    if report["quick"]:
        lines += ["", "QUICK RUN: small pictures and few frames. Do not use these numbers."]
    return "\n".join(lines) + "\n"


# --- The command ------------------------------------------------------------------------------


def results_folder() -> Path | None:
    """In the folder that the owner chose in the app. This test runs without the app's code."""
    settings = Path(os.environ.get("LOCALAPPDATA", "")) / "ShortsStudio" / "settings.json"
    try:
        chosen = json.loads(settings.read_text(encoding="utf-8"))["folder"]
    except OSError, ValueError, KeyError:
        return None
    return Path(chosen) / "blender-test" if chosen else None


def main() -> int:
    parser = argparse.ArgumentParser(description="Tests the look and speed of one 3D shot.")
    parser.add_argument("--blender", type=Path, help="path of blender.exe, if it is not found")
    parser.add_argument("--quick", action="store_true", help="small trial run, about a minute")
    parser.add_argument("--no-cycles", action="store_true", help="skip the Cycles comparison")
    parser.add_argument("--out", type=Path, help="folder for the results")
    options = parser.parse_args()
    results = options.out or results_folder()
    if not results:
        print("Start Shorts Studio once first, or say where the results go with --out.")
        return 2

    blender = find_blender(options.blender)
    if not blender:
        print("Blender was not found. Install Blender 5.2 LTS, or give its path with --blender.")
        return 2
    version = blender_version(blender)
    if not version.startswith(f"{WANTED_VERSION}."):
        print(f"This test needs Blender {WANTED_VERSION} LTS. Found: {version} at {blender}")
        return 2
    folder = results / datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    folder.mkdir(parents=True)
    print(f"Blender {version}\nResults folder: {folder}\n")

    card = ask_card("name", "driver_version", "memory.total")
    frames = 3 if options.quick else SHOT_FRAMES
    size = ["--percent", "25"] if options.quick else []
    report = {
        "date": datetime.now().isoformat(timespec="seconds"),
        "quick": options.quick,
        "card": dict(zip(("name", "driver", "memory_mib"), card, strict=True)) if card else None,
        "frames_expected": frames,
    }
    keep_awake(True)
    try:
        print(f"Rendering {frames} frames with EEVEE. The first one takes longer.")
        report["eevee"] = run_blender(blender, folder, "eevee", ["--frames", str(frames), *size])
        if report["eevee"]["complete"] and not options.no_cycles:
            print("Rendering one frame with Cycles, for comparison.")
            middle = ["--frames", str(frames), "--render", str(frames // 2 + 1)]
            report["cycles"] = run_blender(blender, folder, "cycles", [*middle, *size])
        if report["eevee"]["complete"]:
            print("Making the video.")
            command = [blender, "--background", "--factory-startup", "--python-exit-code", "1"]
            command += ["--python", HERE / "make_video.py", "--", folder / "eevee"]
            command += [folder / "shot.mp4"]
            with (folder / "video.log").open("w", encoding="utf-8") as log:
                subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=600)
    finally:
        keep_awake(False)

    eevee = report["eevee"]
    report["verdict"] = verdict(eevee["complete"], eevee.get("video_hours"), eevee["vram_peak_mib"])
    if options.quick and eevee["complete"]:
        report["verdict"] = "The quick run works. Now run the full test, without --quick."
    (folder / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    text = summary(report)
    (folder / "report.txt").write_text(text, encoding="utf-8")
    print("\n" + text)
    print(f"Look at the result in: {folder}")
    return 0 if eevee["complete"] else 1


if __name__ == "__main__":
    sys.exit(main())
