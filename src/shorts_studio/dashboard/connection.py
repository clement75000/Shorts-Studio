"""Whether the app can use Claude, for the bar at the top of every page."""

import threading
import time
from collections.abc import Callable

CHECK_AGAIN = 60  # seconds, because each check starts Claude Code
CHECK_AGAIN_AFTER_A_PROBLEM = 10  # the owner may be signing in


class ClaudeConnection:
    """Remembers the last check, and makes the next one in the background: no page waits for it."""

    def __init__(self, check_login: Callable[[], None] | None):
        """`check_login` raises an error with its reason. Without it, Claude is a pretend one."""
        self._check_login = check_login
        self._lock = threading.Lock()
        self._checking = False
        self._next_check = 0.0
        self._state = (
            "checking",
            "Checking Claude",
            "The app is asking Claude Code who is signed in.",
        )
        if not check_login:
            self._state = ("connected", "Connected", "Pretend tools: nobody needs to sign in.")

    def look(self) -> dict[str, str]:
        with self._lock:
            stale = not self._checking and time.monotonic() >= self._next_check
            if self._check_login and stale:
                self._checking = True
                threading.Thread(target=self._check, name="claude login", daemon=True).start()
            return dict(zip(("state", "label", "detail"), self._state, strict=True))

    def _check(self) -> None:
        state = ("connected", "Claude connected", "Signed in to Claude with your plan.")
        wait = CHECK_AGAIN
        try:
            self._check_login()
        except Exception as error:  # whatever it is, the owner should see it
            state = ("problem", "Claude not connected", str(error) or type(error).__name__)
            wait = CHECK_AGAIN_AFTER_A_PROBLEM
        with self._lock:
            self._state = state
            self._next_check = time.monotonic() + wait
            self._checking = False
