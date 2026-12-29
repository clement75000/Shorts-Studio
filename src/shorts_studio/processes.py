"""Ties a program that the app starts to the app, and keeps the computer awake for it."""

import ctypes
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any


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
