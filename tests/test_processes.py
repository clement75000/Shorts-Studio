"""Asking Windows not to sleep. The request is real, and ends with the test."""

import ctypes
import sys

import pytest

from shorts_studio.processes import CONTINUOUS, SYSTEM_NEEDED, awake


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows is asked")
def test_a_short_work_does_not_end_the_request_of_a_longer_one() -> None:
    def needed() -> bool:
        ask = ctypes.windll.kernel32.SetThreadExecutionState
        ask.argtypes, ask.restype = (ctypes.c_uint32,), ctypes.c_uint32
        now = ask(CONTINUOUS)  # it answers with the state before
        ask(CONTINUOUS | now)
        return bool(now & SYSTEM_NEEDED)

    assert not needed()
    with awake():
        assert needed()
        with awake():
            assert needed()
        assert needed()
    assert not needed()


def test_other_systems_are_left_alone() -> None:
    with awake():
        pass
