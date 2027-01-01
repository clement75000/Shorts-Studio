"""Ties a program that the app starts to the app, and keeps the computer awake for it."""

import ctypes
import subprocess
import sys
import threading
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from shorts_studio.modules import Paused


class _Limits(ctypes.Structure):
    """JOBOBJECT_EXTENDED_LIMIT_INFORMATION, from Windows."""

    _fields_ = (
        ("process_time", ctypes.c_int64),
        ("job_time", ctypes.c_int64),
        ("flags", ctypes.c_uint32),
        ("least_memory", ctypes.c_size_t),
        ("most_memory", ctypes.c_size_t),
        ("processes", ctypes.c_uint32),
        ("affinity", ctypes.c_size_t),
        ("priority", ctypes.c_uint32),
        ("scheduling", ctypes.c_uint32),
        ("counters", ctypes.c_uint64 * 6),
        ("memory", ctypes.c_size_t * 4),
    )


EXTENDED_LIMITS = 9
STOP_WHEN_CLOSED = 0x2000


def tie_to_app(process: subprocess.Popen) -> Any:
    """On Windows, stops the program if the app disappears, even if its window was closed.

    Keep the answer as long as the program runs: when it is gone, so is the program.
    """
    if sys.platform != "win32":
        return None
    windows = ctypes.WinDLL("kernel32", use_last_error=True)
    windows.CreateJobObjectW.restype = ctypes.c_void_p
    windows.CreateJobObjectW.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p)
    windows.SetInformationJobObject.argtypes = (
        *(ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32),
    )
    windows.AssignProcessToJobObject.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
    windows.CloseHandle.argtypes = (ctypes.c_void_p,)
    job = windows.CreateJobObjectW(None, None)
    limits = _Limits(flags=STOP_WHEN_CLOSED)
    tied = (
        job
        and windows.SetInformationJobObject(
            job, EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)
        )
        and windows.AssignProcessToJobObject(job, int(process._handle))
    )
    if not tied:  # the program still works; it is only not tied
        if job:
            windows.CloseHandle(job)
        return None
    return _Tie(windows, job)


class _Tie:
    def __init__(self, windows: Any, job: int):
        self._windows, self._job = windows, job

    def close(self) -> None:
        if self._job:
            self._windows.CloseHandle(self._job)
            self._job = None

    def __del__(self) -> None:
        self.close()


CONTINUOUS, SYSTEM_NEEDED = 0x80000000, 0x00000001


@contextmanager
def awake() -> Iterator[None]:
    """Asks Windows not to sleep during long work. The screen may still turn off."""
    if sys.platform != "win32":
        yield
        return
    ask = ctypes.windll.kernel32.SetThreadExecutionState
    ask.argtypes, ask.restype = (ctypes.c_uint32,), ctypes.c_uint32
    before = ask(CONTINUOUS | SYSTEM_NEEDED)
    try:
        yield
    finally:
        ask(CONTINUOUS | before)  # a longer work around this one still needs it


def run_tied(
    command: Sequence[str | Path],
    folder: Path,
    environment: Mapping[str, str],
    said: Path,
    closing: threading.Event,
    minutes: float,
) -> int:
    """Runs a program until it ends, and writes what it says in `said`. Returns its code.

    It stops when `closing` is set, which raises Paused, and after `minutes`.
    """
    if closing.is_set():
        raise Paused("The app was closed")
    with said.open("w", encoding="utf-8") as output, awake():
        process = subprocess.Popen(  # noqa: S603 - our own commands, without a shell
            [str(part) for part in command],
            cwd=folder,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
        tie = tie_to_app(process)
        end = time.monotonic() + minutes * 60
        try:
            while process.poll() is None:
                if closing.wait(0.1):
                    raise Paused("The app was closed. This is made again later")
                if time.monotonic() > end:
                    output.write(f"\nIt was stopped after {minutes} minutes")
                    return 1
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            if tie:
                tie.close()
    return process.returncode
