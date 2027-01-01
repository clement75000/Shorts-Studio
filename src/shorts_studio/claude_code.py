"""The real Claude module: runs `claude -p` on the owner's plan, and never with a key.

Section 6 of the technical plan explains the protections. In short: the command gets a clean
environment and its own settings folder, and it is checked before and during every run.
"""

import json
import logging
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from shorts_studio import usage
from shorts_studio.chat import Talk
from shorts_studio.modules import Paused, PlanLimit
from shorts_studio.processes import tie_to_app

log = logging.getLogger(__name__)

# The only variables that the command receives. Everything else could hold a key, or send the
# requests to a paid service.
ALLOWED_VARIABLES = frozenset(
    {
        *("PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP"),
        *("USERPROFILE", "HOMEDRIVE", "HOMEPATH", "USERNAME", "APPDATA", "LOCALAPPDATA"),
        *("PROGRAMDATA", "PROGRAMFILES", "HOME", "USER", "LANG", "TMPDIR"),
    }
)
ISOLATION = (
    "--safe-mode",  # no hooks, plugins, skills or personal instructions
    "--setting-sources=",  # no settings files
    "--strict-mcp-config",  # no MCP servers
    "--disallowedTools=mcp__*",  # no connectors from the claude.ai account
    "--disable-slash-commands",
    "--no-session-persistence",
    "--permission-prompts=none",  # nobody is there to answer
)
# How Claude Code returns an answer in the wanted format, and how Claude may end a conversation.
OWN_TOOLS = {"StructuredOutput", "EndConversation"}
# For the 3D work only: Claude may run any command and change any file. It never gets a tool that
# reads web pages.
SHELL = "PowerShell" if sys.platform == "win32" else "Bash"
WORK_TOOLS = (SHELL, "Read", "Write", "Edit", "Glob", "Grep")
LOOK_TOOLS = ("Read",)  # for the art director, who only looks at pictures
WORK_SETTINGS = {"CLAUDE_CODE_USE_POWERSHELL_TOOL": "1"} if sys.platform == "win32" else {}
# For simple tasks. All others get the model that Claude Code uses on the owner's plan.
LIGHT_MODEL = "sonnet"
WAIT_WITHOUT_TIME = timedelta(minutes=30)
LIMIT_REACHED = re.compile(r"\bhit your\b.{0,30}\blimit\b|\busage limit reached\b", re.IGNORECASE)
INSTALL = "irm https://claude.ai/install.ps1 | iex"
LOGIN = r".\.venv\Scripts\shorts-studio.exe claude login"
CREDITS_PAGE = "https://claude.ai/settings/usage"


class ClaudeError(Exception):
    """Claude could not answer. The message says why, in plain words."""


def settings_folder() -> Path:
    """The app's own Claude Code folder. It holds the login, so it is outside the project."""
    if sys.platform == "win32":
        return Path(os.environ["LOCALAPPDATA"]) / "ShortsStudio" / "claude"
    return Path.home() / ".config" / "shorts-studio" / "claude"


def find_command() -> list[str]:
    if sys.platform != "win32":
        found = shutil.which("claude")
    else:
        # Only the .exe: a .cmd file would pass the prompt's settings through cmd.exe, which
        # changes quotes and other characters.
        usual = Path.home() / ".local" / "bin" / "claude.exe"
        found = shutil.which("claude.exe") or (str(usual) if usual.is_file() else None)
    if not found:
        raise ClaudeError(f"Claude Code was not found. Install it in PowerShell with: {INSTALL}")
    return [found]


def clean_environment(folder: Path, original: Mapping[str, str]) -> dict[str, str]:
    kept = {name: value for name, value in original.items() if name.upper() in ALLOWED_VARIABLES}
    return kept | {"CLAUDE_CONFIG_DIR": str(folder), "DISABLE_AUTOUPDATER": "1"}


class ClaudeCode:
    def __init__(
        self,
        command: Sequence[str] | None = None,
        folder: Path | None = None,
        minutes: float = 15,
    ):
        self._command = list(command) if command else None
        self._folder = folder or settings_folder()
        self._seconds = minutes * 60
        self._pause: PlanLimit | None = None
        self._closing = threading.Event()

    # --- For the pipeline ---

    def ask(self, prompt: str, schema: dict[str, Any], tools: Sequence[str] = ()) -> Any:
        with tempfile.TemporaryDirectory(prefix="shorts-studio-claude-") as empty:
            return self.ask_in(Path(empty), prompt, schema, tools)

    def work(
        self,
        folder: Path,
        prompt: str,
        schema: dict[str, Any],
        on_open: Callable[[str], None] | None = None,
    ) -> Any:
        """Claude works in a folder, and runs any command it wants on this computer.

        The plan login is checked as for a question. The commands are not restricted: this is
        the owner's decision, for the 3D scenes only. There is no time limit, also by their
        decision: only closing the app stops it.

        `on_open` gets each file path or command that Claude reads with.
        """
        return self.ask_in(folder, prompt, schema, WORK_TOOLS, works=True, on_open=on_open)

    def look(
        self,
        folder: Path,
        prompt: str,
        schema: dict[str, Any],
        on_open: Callable[[str], None] | None = None,
    ) -> Any:
        """Claude looks at the pictures of a folder. It can read files, and change nothing."""
        return self.ask_in(folder, prompt, schema, LOOK_TOOLS, on_open=on_open)

    def stop(self) -> None:
        """The app is closing: stops the 3D work. A question is short, so it is finished."""
        self._closing.set()

    def ask_in(
        self,
        work_folder: Path,
        prompt: str,
        schema: dict[str, Any],
        tools: Sequence[str] = (),
        works: bool = False,
        on_open: Callable[[str], None] | None = None,
    ) -> Any:
        if self._pause and self._pause.until > datetime.now(UTC):
            raise self._pause
        self._pause = None
        self.check_login()
        arguments = ["-p", "--output-format=stream-json", "--verbose", *ISOLATION]
        arguments += [f"--tools={','.join(tools)}", f"--json-schema={json.dumps(schema)}"]
        if usage.is_light():
            arguments.append(f"--model={LIGHT_MODEL}")
        if tools:
            arguments.append(f"--allowedTools={','.join(tools)}")
        talk, meter = Talk(prompt), usage.Meter()
        try:
            answer = self._talk(talk, meter, arguments, work_folder, prompt, tools, works, on_open)
        except BaseException as error:
            talk.stopped(error)
            meter.close(error)
            raise
        talk.answer(answer)
        meter.close()
        return answer

    def _talk(
        self,
        talk: Talk,
        meter: usage.Meter,
        arguments: list[str],
        work_folder: Path,
        prompt: str,
        tools: Sequence[str],
        works: bool,
        on_open: Callable[[str], None] | None,
    ) -> Any:
        started, result = False, None
        with self._run(arguments, work_folder, prompt, works) as events:
            for event in events:
                talk.event(event)
                meter.event(event)
                match event.get("type"), event.get("subtype"):
                    case "system", "init":
                        _check_isolation(event, tools)
                        started = True
                    case "assistant", _ if on_open:
                        for text in _opened(event):
                            on_open(text)
                    case "rate_limit_event", _:
                        self._note_limit(event.get("rate_limit_info") or {})
                    case "result", _:
                        result = event
        if not result:
            raise ClaudeError("Claude Code stopped without an answer")
        return self._answer(result, started)

    # --- For the owner ---

    def version(self) -> str:
        return self._simple("--version").stdout.strip()

    def check_login(self) -> None:
        """Makes sure that the plan login is used. This costs nothing."""
        done = self._simple("auth", "status")
        try:
            status = json.loads(done.stdout)
        except json.JSONDecodeError:
            raise ClaudeError(f"Claude Code did not say who is signed in: {done.stderr}") from None
        if not status.get("loggedIn"):
            raise ClaudeError(f"Not signed in to Claude. Run: {LOGIN}")
        method, provider = status.get("authMethod"), status.get("apiProvider")
        if method != "claude.ai" or provider != "firstParty":
            raise ClaudeError(
                f"Stopped: Claude Code would use {method} ({provider}) instead of your plan,"
                f" which could cost money. Run: {LOGIN}"
            )

    def login(self) -> int:
        """Opens the browser to sign in with the plan. The app never sees the password."""
        self._folder.mkdir(parents=True, exist_ok=True)
        return subprocess.run(  # noqa: S603 - fixed arguments
            [*self._program(), "auth", "login", "--claudeai"], env=self._environment()
        ).returncode

    # --- Inside ---

    def _program(self) -> list[str]:
        if self._command is None:
            self._command = find_command()
        return self._command

    def _environment(self) -> dict[str, str]:
        return clean_environment(self._folder, os.environ)

    def _simple(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        self._folder.mkdir(parents=True, exist_ok=True)
        try:
            return subprocess.run(  # noqa: S603 - fixed arguments
                [*self._program(), *arguments],
                env=self._environment(),
                cwd=self._folder,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ClaudeError(f"Claude Code could not start: {error}") from error

    @contextmanager
    def _run(
        self, arguments: list[str], folder: Path, prompt: str, works: bool
    ) -> Iterator[Iterator[dict]]:
        """Starts the command and gives its events. It is always stopped at the end."""
        # In its own group, so that Ctrl+C in the terminal lets the current step finish.
        group = (
            {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
            if sys.platform == "win32"
            else {"start_new_session": True}
        )
        with tempfile.TemporaryFile() as errors:
            process = subprocess.Popen(  # noqa: S603 - the prompt goes through stdin
                [*self._program(), *arguments],
                env=self._environment() | (WORK_SETTINGS if works else {}),
                cwd=folder,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=errors,
                **group,
            )
            # Also stops the programs that Claude started, such as Blender.
            tie = tie_to_app(process) if works else None
            lines: queue.Queue[bytes | None] = queue.Queue()
            threads = [
                threading.Thread(target=_write, args=(process.stdin, prompt), daemon=True),
                threading.Thread(target=_read, args=(process.stdout, lines), daemon=True),
            ]
            for thread in threads:
                thread.start()
            try:
                yield self._events(lines, works)
            finally:
                process.kill()
                if tie:
                    tie.close()
                process.wait()
                for thread in threads:
                    thread.join(5)
                process.stdout.close()
                errors.seek(0)
                if text := errors.read().decode("utf-8", "replace").strip():
                    log.info("Claude Code said: %s", text[-2000:])

    def _events(self, lines: queue.Queue[bytes | None], works: bool) -> Iterator[dict]:
        deadline = math.inf if works else time.monotonic() + self._seconds
        while True:
            if works and self._closing.is_set():
                raise Paused("The app was closed. Claude's 3D work is kept")
            try:
                line = lines.get(timeout=min(0.5, max(0, deadline - time.monotonic())))
            except queue.Empty:
                if time.monotonic() < deadline:
                    continue
                minutes = self._seconds / 60
                raise ClaudeError(f"Claude did not finish within {minutes:g} minutes") from None
            if line is None:
                return
            try:
                event = json.loads(line)
            except ValueError:
                continue  # not an event, such as a warning
            if isinstance(event, dict):
                yield event

    def _note_limit(self, info: dict[str, Any]) -> None:
        """Remembers to stop before the plan's limit is passed, or once it is reached."""
        until = _time(info.get("resetsAt"))
        if info.get("status") == "rejected":
            self._pause = PlanLimit("Your Claude plan's limit is reached", until)
        elif info.get("overageEnabled") or info.get("isUsingOverage"):
            self._pause = PlanLimit(
                "Your Claude plan is close to its limit and usage credits are on, so going on"
                f" could cost money. To continue sooner, turn them off at {CREDITS_PAGE} and"
                " restart the app",
                until,
            )

    def _answer(self, result: dict[str, Any], started: bool) -> Any:
        if result.get("is_error") or result.get("subtype") != "success":
            kind = result.get("api_error")
            reason = result.get("result") or "; ".join(result.get("errors", []))
            # A limit reached in the middle of a long work can come with another code, or none.
            reached = kind == "rate_limit" or LIMIT_REACHED.search(reason)
            if reached or (self._pause and kind is None):
                self._pause = self._pause or PlanLimit("Your Claude plan's limit is reached", None)
                raise self._pause
            if kind in ("no_credential", "authentication_failed"):
                raise ClaudeError(f"Not signed in to Claude. Run: {LOGIN}")
            raise ClaudeError(f"Claude stopped: {reason or result.get('subtype')}")
        if not started:
            raise ClaudeError("Stopped: Claude Code did not say which login and tools it used")
        if result.get("structured_output") is None:
            raise ClaudeError("Claude did not answer in the expected format")
        return result["structured_output"]


def _check_isolation(event: dict[str, Any], tools: Sequence[str]) -> None:
    """Stops the run if a key, a connector or an unexpected tool is present."""
    source = event.get("apiKeySource")
    if source != "none":
        raise ClaudeError(f"Stopped: Claude Code found a paid key ({source})")
    servers = [server.get("name", "?") for server in event.get("mcp_servers", [])]
    if servers:
        raise ClaudeError(f"Stopped: Claude Code loaded connectors: {', '.join(servers)}")
    extra = set(event.get("tools", [])) - set(tools) - OWN_TOOLS
    if extra:
        raise ClaudeError(f"Stopped: Claude Code has unexpected tools: {', '.join(sorted(extra))}")


def _opened(event: dict[str, Any]) -> list[str]:
    """What Claude reads in this event: file paths, and commands that may read files."""
    message = event.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    found = []
    for part in content if isinstance(content, list) else []:
        if isinstance(part, dict) and part.get("name") in ("Read", SHELL):
            given = part.get("input")
            values = given.values() if isinstance(given, dict) else ()
            found += [value for value in values if isinstance(value, str)]
    return found


def _time(seconds: Any) -> datetime:
    now = datetime.now(UTC)
    if isinstance(seconds, int | float) and seconds > now.timestamp():
        return datetime.fromtimestamp(seconds, UTC)
    return now + WAIT_WITHOUT_TIME


def _write(pipe, text: str) -> None:
    try:
        with pipe:
            pipe.write(text.encode("utf-8"))
    except OSError:
        pass  # the command stopped before reading everything; its result says why


def _read(pipe, lines: queue.Queue[bytes | None]) -> None:
    try:
        for line in pipe:
            lines.put(line)
    except OSError, ValueError:
        pass
    lines.put(None)


# --- The check on the owner's computer --------------------------------------------------------

TRAPS = {
    "ANTHROPIC_API_KEY": "planted-by-the-check",
    "ANTHROPIC_AUTH_TOKEN": "planted-by-the-check",
    "ANTHROPIC_BASE_URL": "http://127.0.0.1:9",
}


def check(claude: ClaudeCode, show=print) -> bool:
    """Plants fake keys, a hook and a connector, and confirms that none of them is used.

    It asks Claude one very short question, which uses a little of the plan.
    """
    before = {name: os.environ.get(name) for name in TRAPS}
    with tempfile.TemporaryDirectory(prefix="shorts-studio-check-") as name:
        folder = Path(name)
        proof = folder / "hook-ran.txt"
        hook = {"type": "command", "command": f'echo ran > "{proof.as_posix()}"'}
        (folder / ".claude").mkdir()
        (folder / ".claude" / "settings.json").write_text(
            json.dumps(
                {
                    "apiKeyHelper": "echo planted-by-the-check",
                    "env": {"ANTHROPIC_API_KEY": "planted-by-the-check"},
                    "hooks": {"SessionStart": [{"hooks": [hook]}]},
                }
            ),
            encoding="utf-8",
        )
        (folder / ".mcp.json").write_text(
            json.dumps({"mcpServers": {"planted": {"command": "planted-by-the-check"}}}),
            encoding="utf-8",
        )
        schema = {
            "type": "object",
            "properties": {"word": {"type": "string"}},
            "required": ["word"],
        }
        try:
            show(f"Claude Code: {claude.version()}")
            os.environ.update(TRAPS)
            claude.check_login()
            show("Login: your Claude plan")
            answer = claude.ask_in(folder, "Answer with the word: ready", schema)
            if proof.exists():
                raise ClaudeError("Stopped: a hook from a settings file was run")
        except (ClaudeError, PlanLimit) as error:
            show(f"Problem: {error}")
            return False
        finally:
            for variable, value in before.items():
                if value is None:
                    os.environ.pop(variable, None)
                else:
                    os.environ[variable] = value
    show("Fake keys, hook and connector: ignored, as they should be")
    show(f"Claude answered: {answer.get('word')}")
    show(f"\nEverything works. Also check that usage credits are off: {CREDITS_PAGE}")
    return True
